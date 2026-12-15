# inbox-server

Web form that creates a note in the Obsidian vault inbox, then commits and pushes it.

- File: `<INBOX_DIR>/yyyy-MM-dd-<title>.md`. The title keeps only letters, digits, `-` and `_`; whitespace becomes `-`. An empty title becomes `note`.
- If the file exists, a 6-char hash of the timestamp is appended.
- Flow: `git pull --rebase --autostash`, write file, `git commit -m <filename> -- <file>`, `git push`. If the push is rejected, it pulls and pushes once more.
- Git auth uses the user's SSH key (`~/.ssh`). No API key.
- No auth on the server. `HOST` is a comma-separated list of addresses to bind (Tailscale and LAN).
- Python 3 stdlib only.

## Setup

```
cp .env.example .env
python3 server.py
```

## systemd (user service)

```
mkdir -p ~/.config/systemd/user
ln -s ~/ws/inbox-server/inbox-server.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now inbox-server
sudo loginctl enable-linger "$USER"
journalctl --user -u inbox-server -f
```
