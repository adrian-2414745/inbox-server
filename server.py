import hashlib
import html
import os
import re
import subprocess
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

BASE_DIR = Path(__file__).resolve().parent
MAX_BODY = 1024 * 1024
GIT_TIMEOUT = 60
LOCK = threading.Lock()


def load_env(path):
    env = {}
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            env[key.strip()] = value.strip().strip('"').strip("'")
    return env


ENV = {**load_env(BASE_DIR / ".env"), **{k: v for k, v in os.environ.items() if k in ("VAULT_PATH", "INBOX_DIR", "HOST", "PORT")}}
VAULT_PATH = Path(ENV["VAULT_PATH"]).expanduser().resolve()
INBOX_DIR = ENV.get("INBOX_DIR", "01 inbox")
HOSTS = [h.strip() for h in ENV.get("HOST", "127.0.0.1").split(",") if h.strip()]
PORT = int(ENV.get("PORT", "8555"))

PAGE = """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Inbox</title>
<style>
body {{ font-family: system-ui, sans-serif; max-width: 640px; margin: 2rem auto; padding: 0 1rem; }}
input, textarea, button {{ width: 100%; box-sizing: border-box; font: inherit; padding: .5rem; margin-bottom: .75rem; }}
textarea {{ min-height: 50vh; }}
.ok {{ color: #070; }}
.err {{ color: #b00; white-space: pre-wrap; }}
</style>
</head>
<body>
{message}
<form method="post" action="/">
<input name="title" placeholder="Title" required autofocus>
<textarea name="content" placeholder="Content" required></textarea>
<button type="submit" disabled>Send</button>
</form>
<script>
const form = document.querySelector("form");
const button = form.querySelector("button");
const update = () => {{ button.disabled = !form.title.value.trim() || !form.content.value.trim(); }};
form.addEventListener("input", update);
form.addEventListener("submit", () => {{ button.disabled = true; }});
update();
</script>
</body>
</html>
"""


def slugify(title):
    slug = re.sub(r"\s+", "-", title.strip())
    slug = re.sub(r"[^\w-]", "", slug)
    slug = re.sub(r"-{2,}", "-", slug).strip("-_")
    return slug or "note"


def git(*args):
    result = subprocess.run(
        ["git", "-C", str(VAULT_PATH), *args],
        capture_output=True,
        text=True,
        timeout=GIT_TIMEOUT,
    )
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed:\n{result.stderr.strip() or result.stdout.strip()}")
    return result.stdout


def pull():
    try:
        git("pull", "--rebase", "--autostash")
    except RuntimeError:
        subprocess.run(["git", "-C", str(VAULT_PATH), "rebase", "--abort"], capture_output=True, timeout=GIT_TIMEOUT)
        raise


def create_note(title, content):
    with LOCK:
        pull()
        inbox = VAULT_PATH / INBOX_DIR
        inbox.mkdir(parents=True, exist_ok=True)
        now = datetime.now()
        base = f"{now:%Y-%m-%d}-{slugify(title)}"
        path = inbox / f"{base}.md"
        if path.exists():
            suffix = hashlib.sha1(str(time.time_ns()).encode()).hexdigest()[:6]
            path = inbox / f"{base}-{suffix}.md"
        path.write_text(content.replace("\r\n", "\n"), encoding="utf-8")
        rel = str(path.relative_to(VAULT_PATH))
        git("add", "--", rel)
        git("commit", "-m", path.name, "--", rel)
        try:
            git("push")
        except RuntimeError:
            pull()
            git("push")
        return path.name


class Handler(BaseHTTPRequestHandler):
    def send_html(self, status, body):
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urlparse(self.path)
        if url.path != "/":
            self.send_html(404, "not found")
            return
        query = parse_qs(url.query)
        message = ""
        if "ok" in query:
            message = f'<p class="ok">Saved {html.escape(query["ok"][0])}</p>'
        self.send_html(200, PAGE.format(message=message))

    def do_POST(self):
        if urlparse(self.path).path != "/":
            self.send_html(404, "not found")
            return
        length = int(self.headers.get("Content-Length", 0))
        if length > MAX_BODY:
            self.send_html(413, "too large")
            return
        form = parse_qs(self.rfile.read(length).decode("utf-8"), keep_blank_values=True)
        title = form.get("title", [""])[0]
        content = form.get("content", [""])[0]
        if not title.strip() or not content.strip():
            self.send_html(400, PAGE.format(message='<p class="err">Title and content are required</p>'))
            return
        try:
            name = create_note(title, content)
        except Exception as exc:
            self.send_html(500, PAGE.format(message=f'<p class="err">{html.escape(str(exc))}</p>'))
            return
        self.send_response(303)
        self.send_header("Location", f"/?ok={quote(name)}")
        self.send_header("Content-Length", "0")
        self.end_headers()


def main():
    servers = [ThreadingHTTPServer((host, PORT), Handler) for host in HOSTS]
    for host in HOSTS:
        print(f"serving on http://{host}:{PORT} vault={VAULT_PATH} inbox={INBOX_DIR}", flush=True)
    threads = [threading.Thread(target=s.serve_forever, daemon=True) for s in servers]
    for t in threads:
        t.start()
    for t in threads:
        t.join()


if __name__ == "__main__":
    main()
