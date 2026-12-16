<div align="center">

<img src="screenshots/banner.png" alt="VPS Manager: free SSH and RDP server manager for Windows" width="100%">

# VPS Manager: SSH & RDP Server Manager for Windows

**A free, open-source, Termius-style control centre for your VPS and cloud servers.**
Live CPU / RAM / disk stats, one-click SSH, SFTP and Remote Desktop, and reusable command snippets, all in one fast desktop app.

[![Platform](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-0078D6?logo=windows&logoColor=white)](#-requirements)
[![Python](https://img.shields.io/badge/python-3.9%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Dependencies](https://img.shields.io/badge/dependencies-none-22c55e)](#-quick-start)
[![License: MIT](https://img.shields.io/badge/license-MIT-6366f1)](LICENSE)
[![Stars](https://img.shields.io/github/stars/manishter/vps-manager?style=flat&color=f59e0b)](https://github.com/manishter/vps-manager/stargazers)

[Features](#-features) · [Screenshots](#-screenshots) · [Quick start](#-quick-start) · [Build the .exe](#-build-a-standalone-exe) · [FAQ](#-faq)

</div>

---

## 🚀 Why VPS Manager?

If you look after a few servers (an Oracle Cloud free-tier VPS, a DigitalOcean droplet, a home-lab box, a Windows PC), you probably keep a messy list of IPs, usernames, ports and key files, and retype `ssh -i ... user@host` every day.

**VPS Manager** puts every server on one dashboard. It shows which ones are **online**, how busy they are (**CPU, RAM, disk, uptime**) and lets you **connect in one click**. It uses the OpenSSH client already built into Windows, so it needs no agent on your servers, no account and no subscription.

## ✨ Features

| | Feature | What it does |
|---|---|---|
| 🖥️ | **One dashboard for every host** | Linux servers over **SSH** and Windows machines over **RDP**, organised with groups, colour tags and notes |
| 🟢 | **Live online / offline status** | Checks every host's port and shows latency in ms, plus totals for hosts online, offline and average latency |
| 📊 | **Agentless server monitoring** | CPU load, RAM, disk usage, uptime and OS version read over SSH. Nothing to install on the server |
| ⚡ | **One-click connect** | Opens SSH in a **Windows Terminal** tab (or a console), **SFTP** for file transfer, and **Remote Desktop** (`mstsc`) with display, clipboard and drive options |
| 🧩 | **Command snippets** | Save commands like `df -h`, `docker ps` or `sudo apt upgrade` and run them on any host from its menu |
| 📥 | **Import `~/.ssh/config`** | Bring in all your existing SSH hosts in one go |
| ⌨️ | **Keyboard-first** | `Ctrl+K` or `/` to search, `Enter` to connect to the first match, `N` for a new host, `R` to refresh |
| 🔒 | **Private by design** | Runs only on `127.0.0.1` behind a random per-session token. Your server list never leaves your PC |
| 🪶 | **Lightweight** | A single Python file using only the standard library. Optional one-file `.exe` build |

## 📸 Screenshots

<div align="center">

**Dashboard: every server, its status and live resource usage**
<img src="screenshots/dashboard.png" alt="VPS Manager dashboard showing SSH servers with live CPU, RAM and disk usage" width="900">

<br><br>

| Add a host (SSH or RDP) | Quick actions & snippets |
|:---:|:---:|
| <img src="screenshots/add-host.png" alt="Add a new SSH or RDP host with key file, group and colour" width="440"> | <img src="screenshots/quick-actions.png" alt="Host menu with command snippets, copy SSH command, edit and duplicate" width="440"> |

| Command snippets | Windows Remote Desktop host |
|:---:|:---:|
| <img src="screenshots/snippets.png" alt="Edit reusable command snippets such as df -h and docker ps" width="440"> | <img src="screenshots/rdp-host.png" alt="Windows RDP host card with display, clipboard and drive settings" width="440"> |

<sub>Screenshots use example hosts and documentation IP addresses.</sub>

</div>

## ⚡ Quick start

1. Install **Python 3.9+** from [python.org](https://www.python.org/downloads/) and tick *Add Python to PATH*.
2. Download this repo (**Code → Download ZIP**) or clone it:
   ```bash
   git clone https://github.com/manishter/vps-manager.git
   ```
3. Double-click **`VPS Manager.pyw`**.

The app opens in its own window (an Edge app window, or Chrome or your default browser if Edge isn't there). Click **New host**, or **Import ~/.ssh/config** to start.

## 📦 Build a standalone .exe

Run **`build.bat`**. It will:

1. install `pywebview` and `pyinstaller`
2. build `dist\VPS Manager.exe` with a native window and the app icon
3. add **Desktop** and **Start menu** shortcuts

## 🧰 Requirements

- Windows 10 or 11
- Python 3.9 or newer (only to run from source or to build)
- **OpenSSH Client**, built into Windows 10/11. If it's missing: *Settings → Apps → Optional features → Add a feature → OpenSSH Client*
- Optional: [Windows Terminal](https://aka.ms/terminal) for tabbed SSH sessions

## 🔐 Security & privacy

- **Your SSH keys are never copied or uploaded.** The app stores only the *path* to a key and passes it to `ssh -i`.
- Hosts and snippets are saved locally in `%APPDATA%\VPSManager\` (`servers.json`, `snippets.json`), outside this repo.
- The UI server listens on `127.0.0.1` only, on a random port, and every API call needs a random session token.
- RDP passwords are handled by Windows' own Remote Desktop client (*Remember me*), not by this app.
- The `.gitignore` blocks `*.key`, `*.pem` and `servers.json` so they can't be committed by mistake.

## 🛠️ How it works

```
┌────────────── VPS Manager.pyw ──────────────┐
│  Python http.server (127.0.0.1 + token)     │
│   ├─ TCP port check  → online / latency     │
│   ├─ ssh <host> "cat /proc/loadavg; free…"  │──► your Linux servers
│   ├─ wt / cmd  → ssh / sftp sessions        │
│   └─ mstsc .rdp file → Remote Desktop       │──► your Windows machines
│  Vanilla HTML/CSS/JS UI (Edge app window    │
│  or pywebview native window)                │
└─────────────────────────────────────────────┘
```

**Tech stack:** Python (standard library), OpenSSH, Windows Terminal, `mstsc`, vanilla HTML/CSS/JavaScript, optional pywebview + PyInstaller.

## ❓ FAQ

<details>
<summary><b>Is this a free Termius alternative?</b></summary>

Yes. VPS Manager covers the everyday Termius workflow on Windows (a host list, one-click SSH/SFTP, snippets and server status) for free, offline and without an account.
</details>

<details>
<summary><b>Does it work with Oracle Cloud, AWS, DigitalOcean, Hetzner or a Raspberry Pi?</b></summary>

Yes. It works with any Linux machine you can reach over SSH, whatever the provider, and any Windows machine with Remote Desktop turned on.
</details>

<details>
<summary><b>Do I need to install anything on my servers?</b></summary>

No. Stats are read with standard Linux commands over a normal SSH connection.
</details>

<details>
<summary><b>Where is my data stored?</b></summary>

Only on your PC, in <code>%APPDATA%\VPSManager</code>. Use <i>Open data folder</i> in the sidebar to see it.
</details>

## 🗺️ Roadmap

- [ ] Password-protected export / import of the host list
- [ ] Port forwarding (SSH tunnels) from the UI
- [ ] Stats history charts
- [ ] macOS / Linux support

## 🤝 Contributing

Issues and pull requests are welcome. If you find a bug or have an idea, [open an issue](https://github.com/manishter/vps-manager/issues).

## 👤 Author

**Manish Ter**: digital marketer with a technical background, building tools for real problems.

[![Website](https://img.shields.io/badge/website-manishter.com.np-3b82f6)](https://manishter.com.np)
[![LinkedIn](https://img.shields.io/badge/LinkedIn-manishter-0A66C2?logo=linkedin&logoColor=white)](https://www.linkedin.com/in/manishter)
[![GitHub](https://img.shields.io/badge/GitHub-manishter-181717?logo=github)](https://github.com/manishter)

If VPS Manager saves you time, please ⭐ **star the repo**. It helps other people find it.

## 📄 License

Released under the [MIT License](LICENSE).

<!-- Keywords: SSH client for Windows, SSH manager, server manager, VPS manager, RDP manager, Remote Desktop manager, Termius alternative, PuTTY alternative, MobaXterm alternative, server monitoring, SFTP client, Oracle Cloud free tier, home lab, Python desktop app -->
