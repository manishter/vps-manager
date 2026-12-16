# VPS Manager

A lightweight, Termius-style control centre for your servers on Windows. Keep all your Linux (SSH) and Windows (RDP) hosts in one place, see which ones are online, check their load at a glance, and open a session in one click.

Built with plain Python (standard library only) and a single-file HTML/CSS/JS interface.

## Features

- **One dashboard for every host**: Linux over SSH and Windows over RDP, with groups, colour tags and notes
- **Live status**: online/offline check for every host
- **Server stats over SSH**: CPU load, cores, RAM, disk usage, uptime and OS, with no agent to install on the server
- **One-click connect**: opens SSH in a Windows Terminal tab (or a console), SFTP sessions, and RDP through the built-in Remote Desktop client
- **Command snippets**: save common commands (`df -h`, `docker ps`, `apt upgrade`…) and run them on any host
- **Import `~/.ssh/config`** to bring in existing hosts
- **Keyboard-first**: `Ctrl+K` or `/` to search, `Enter` to connect, `N` for a new host, `R` to refresh
- **Private by design**: the UI is served only on `127.0.0.1` behind a random per-session token; your hosts are stored locally in `%APPDATA%\VPSManager`

## Requirements

- Windows 10/11
- Python 3.9+
- OpenSSH Client (built into Windows 10/11; turn it on under *Optional features* if it's missing)

## Run it

Double-click `VPS Manager.pyw`. The app opens in an Edge app window (or Chrome or your default browser if Edge isn't there).

## Build a standalone .exe

Run `build.bat`. It installs `pywebview` and `pyinstaller`, builds `dist\VPS Manager.exe` with a native window, and adds Desktop and Start menu shortcuts.

## Security notes

- SSH keys are never copied or uploaded. The app only stores the **path** to your key file and passes it to `ssh -i`.
- Your server list (`servers.json`) and snippets stay on your machine, outside this repo.
- Never commit private keys (`*.key`, `*.pem`) or your `servers.json`. The `.gitignore` blocks them.

## Tech

Python `http.server` + `subprocess` (OpenSSH, `mstsc`), vanilla HTML/CSS/JS UI, optional `pywebview` for a native window, PyInstaller for packaging.

## Author

**Manish Ter** · [manishter.com.np](https://manishter.com.np) · [LinkedIn](https://www.linkedin.com/in/manishter)

## License

MIT
