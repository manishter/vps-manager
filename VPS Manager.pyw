"""
VPS Manager v2 - a mini Termius for Windows
-------------------------------------------
Double-click to open. Needs only Python (standard library, no pip installs).
The UI runs in a Microsoft Edge "app window" (falls back to Chrome / default browser).
Data: %APPDATA%\\VPSManager\\servers.json and snippets.json
"""
import json
import os
import secrets
import shutil
import socket
import subprocess
import threading
import time
import traceback
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:  # native window when available (pip install pywebview) - used by the .exe build
    import webview
except Exception:
    webview = None
WINDOW = [None]

APP = "VPS Manager"
DATA_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "VPSManager")
SERVERS_FILE = os.path.join(DATA_DIR, "servers.json")
SNIPPETS_FILE = os.path.join(DATA_DIR, "snippets.json")
LOG_FILE = os.path.join(DATA_DIR, "error.log")
TOKEN = secrets.token_urlsafe(24)
NO_WINDOW = 0x08000000 if os.name == "nt" else 0
NEW_CONSOLE = 0x00000010 if os.name == "nt" else 0
LAST_PING = [0.0]
COLORS = ["#3b82f6", "#8b5cf6", "#ec4899", "#f97316", "#eab308", "#22c55e", "#14b8a6", "#64748b"]

DEFAULT_SERVERS = []  # add your own hosts in the app
DEFAULT_SNIPPETS = [
    {"name": "System monitor", "cmd": "htop || top"},
    {"name": "Disk usage", "cmd": "df -h"},
    {"name": "Memory", "cmd": "free -h"},
    {"name": "Docker containers", "cmd": "docker ps"},
    {"name": "Update packages", "cmd": "sudo apt update && sudo apt upgrade -y"},
    {"name": "Recent system logs", "cmd": "journalctl -n 50 --no-pager"},
]


# ------------------------------------------------------------------ storage
def log_error():
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + traceback.format_exc() + "\n")
    except Exception:
        pass


def read_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return json.loads(json.dumps(default))


def write_json(path, data):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


def load_servers():
    first = not os.path.exists(SERVERS_FILE)
    servers = read_json(SERVERS_FILE, DEFAULT_SERVERS)
    for i, s in enumerate(servers):  # upgrade v1 data
        s.setdefault("id", uuid.uuid4().hex)
        s.setdefault("port", 22)
        s.setdefault("key", "")
        s.setdefault("group", "")
        s.setdefault("notes", "")
        s.setdefault("color", COLORS[i % len(COLORS)])
        s.setdefault("type", "ssh")
    write_json(SERVERS_FILE, servers) if servers or first else None
    return servers


def load_snippets():
    if not os.path.exists(SNIPPETS_FILE):
        write_json(SNIPPETS_FILE, DEFAULT_SNIPPETS)
    return read_json(SNIPPETS_FILE, DEFAULT_SNIPPETS)


# ------------------------------------------------------------------ ssh helpers
def target(s):
    return f'{s.get("user") or "root"}@{s["host"]}'


def base_args(tool, s):
    args = [tool]
    if s.get("key"):
        args += ["-i", s["key"]]
    port = str(s.get("port") or 22)
    if port != "22":
        args += ["-P" if tool in ("sftp", "scp") else "-p", port]
    return args


def check(host, port):
    t0 = time.perf_counter()
    try:
        with socket.create_connection((host, int(port or 22)), timeout=3):
            return {"online": True, "ms": round((time.perf_counter() - t0) * 1000)}
    except Exception:
        return {"online": False, "ms": None}


REMOTE_STATS = ("cat /proc/loadavg; nproc; free -m | grep Mem; df -P / | tail -1; "
                "cat /proc/uptime; grep PRETTY_NAME /etc/os-release")


def stats(s):
    if not shutil.which("ssh"):
        return {"ok": False, "error": "OpenSSH client not installed"}
    args = base_args("ssh", s) + ["-o", "BatchMode=yes", "-o", "ConnectTimeout=8",
                                  "-o", "StrictHostKeyChecking=accept-new", target(s), REMOTE_STATS]
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=25,
                           stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "Timed out"}
    if p.returncode != 0:
        err = [l for l in p.stderr.strip().splitlines() if l.strip()]
        return {"ok": False, "error": (err[-1] if err else f"ssh exited with code {p.returncode}")[:160]}
    lines = [l for l in p.stdout.splitlines() if l.strip()]
    try:
        load1 = float(lines[0].split()[0])
        cpus = max(1, int(lines[1].strip()))
        mem = lines[2].split()
        total = int(mem[1])
        avail = int(mem[6]) if len(mem) > 6 else total - int(mem[2])
        disk = int(lines[3].split()[4].rstrip("%"))
        up = int(float(lines[4].split()[0]))
        osname = lines[5].split("=", 1)[1].strip().strip('"') if len(lines) > 5 else "Linux"
        return {"ok": True, "cpu": min(100, round(load1 / cpus * 100)), "cores": cpus, "load": load1,
                "ram": round((total - avail) / total * 100) if total else 0, "ramTotal": total,
                "disk": disk, "uptime": up, "os": osname}
    except Exception:
        return {"ok": False, "error": "Connected, but could not read stats (not Linux?)"}


def launch_rdp(s):
    o = s.get("rdp") or {}
    disp = o.get("display", "full")
    w, h = (1920, 1080) if disp == "full" else (int(x) for x in disp.split("x"))
    port = int(s.get("port") or 3389)
    addr = s["host"] if port == 3389 else f'{s["host"]}:{port}'
    lines = [
        f"full address:s:{addr}",
        f"screen mode id:i:{2 if disp == 'full' else 1}",
        f"desktopwidth:i:{w}", f"desktopheight:i:{h}",
        "smart sizing:i:1", "dynamic resolution:i:1", "session bpp:i:32",
        f"use multimon:i:{1 if o.get('multimon') else 0}",
        f"redirectclipboard:i:{0 if o.get('clipboard') is False else 1}",
        "audiomode:i:0", "autoreconnection enabled:i:1",
        "authentication level:i:2", "prompt for credentials:i:0",
    ]
    if s.get("user"):
        lines.append(f'username:s:{s["user"]}')
    if o.get("drives"):
        lines.append("drivestoredirect:s:*")
    folder = os.path.join(DATA_DIR, "rdp")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f'{s.get("id", "host")}.rdp')
    with open(path, "w", encoding="utf-8") as f:
        f.write("\r\n".join(lines) + "\r\n")
    subprocess.Popen(["mstsc", path])
    return {"ok": True}


def launch(s, tool="ssh", cmd=None):
    if s.get("type") == "rdp":
        return launch_rdp(s)
    if not shutil.which(tool):
        return {"ok": False, "error": f"'{tool}' not found - install OpenSSH Client"}
    args = base_args(tool, s)
    if tool == "ssh":
        args += ["-o", "ServerAliveInterval=60"]
        if cmd:
            args += ["-t", target(s), f"{cmd}; exec bash -l"]
        else:
            args.append(target(s))
    else:
        args.append(target(s))
    title = s.get("name", "VPS") + ("" if tool == "ssh" else " - SFTP")
    wt = shutil.which("wt")
    if wt:
        subprocess.Popen([wt, "-w", "0", "new-tab", "--title", title] + [a.replace(";", "\\;") for a in args])
    else:
        subprocess.Popen(["cmd", "/k", "title", title, "&&"] + args, creationflags=NEW_CONSOLE)
    return {"ok": True}


_browse_lock = threading.Lock()


def browse_key():
    downloads = os.path.join(os.path.expanduser("~"), "Downloads")
    if WINDOW[0] is not None:
        fd = getattr(webview, "FileDialog", None)
        kind = fd.OPEN if fd else webview.OPEN_DIALOG
        res = WINDOW[0].create_file_dialog(kind, directory=downloads)
        return {"path": os.path.normpath(res[0]) if res else ""}
    with _browse_lock:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        path = filedialog.askopenfilename(parent=root, title="Choose PRIVATE key (not the .pub file)",
                                          initialdir=os.path.join(os.path.expanduser("~"), "Downloads"))
        root.destroy()
        return {"path": os.path.normpath(path) if path else ""}


def import_ssh_config():
    path = os.path.join(os.path.expanduser("~"), ".ssh", "config")
    if not os.path.exists(path):
        return {"servers": [], "error": "No ~/.ssh/config file found"}
    out, cur = [], None
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.replace("=", " ", 1).split(None, 1)
            if len(parts) < 2:
                continue
            k, v = parts[0].lower(), parts[1].strip().strip('"')
            if k == "host":
                cur = None
                if not any(c in v for c in "*?!") and " " not in v:
                    cur = {"name": v, "host": v, "port": 22, "user": "", "key": "", "group": "Imported"}
                    out.append(cur)
            elif cur is not None:
                if k == "hostname":
                    cur["host"] = v
                elif k == "user":
                    cur["user"] = v
                elif k == "port":
                    cur["port"] = int(v) if v.isdigit() else 22
                elif k == "identityfile":
                    cur["key"] = os.path.normpath(os.path.expanduser(v))
    for s in out:
        s["user"] = s["user"] or "root"
    return {"servers": out}


# ------------------------------------------------------------------ http api
def r_state(b):
    return {"servers": load_servers(), "snippets": load_snippets(), "dataDir": DATA_DIR,
            "colors": COLORS, "terminal": "Windows Terminal" if shutil.which("wt") else "CMD"}


def r_save_servers(b):
    write_json(SERVERS_FILE, b.get("servers", []))
    return {"ok": True}


def r_save_snippets(b):
    write_json(SNIPPETS_FILE, b.get("snippets", []))
    return {"ok": True}


def r_ping(b):
    LAST_PING[0] = time.time()
    return {"ok": True}


def r_open_folder(b):
    os.makedirs(DATA_DIR, exist_ok=True)
    os.startfile(DATA_DIR)
    return {"ok": True}


ROUTES = {
    "state": r_state,
    "servers": r_save_servers,
    "snippets": r_save_snippets,
    "check": lambda b: check(b["host"], b.get("port", 22)),
    "stats": lambda b: stats(b["server"]),
    "launch": lambda b: launch(b["server"], b.get("tool", "ssh"), b.get("cmd")),
    "browse": lambda b: browse_key(),
    "import": lambda b: import_ssh_config(),
    "folder": r_open_folder,
    "ping": r_ping,
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.split("?")[0] == "/":
            self._send(200, HTML, "text/html; charset=utf-8")
        else:
            self._send(404, "{}")

    def do_POST(self):
        if self.headers.get("X-Token") != TOKEN:
            return self._send(403, '{"error":"forbidden"}')
        fn = ROUTES.get(self.path[len("/api/"):]) if self.path.startswith("/api/") else None
        if not fn:
            return self._send(404, '{"error":"not found"}')
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            res = fn(body)
        except Exception as e:
            log_error()
            res = {"ok": False, "error": str(e)}
        self._send(200, json.dumps(res))


def find_browser():
    edge, chrome = [], []
    for env in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if base:
            edge.append(os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"))
            chrome.append(os.path.join(base, "Google", "Chrome", "Application", "chrome.exe"))
    for c in edge + chrome:
        if os.path.exists(c):
            return c
    return shutil.which("msedge") or shutil.which("chrome")


def main():
    os.makedirs(DATA_DIR, exist_ok=True)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    url = f"http://127.0.0.1:{srv.server_address[1]}/?t={TOKEN}"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    started = time.time()
    if webview is not None:
        try:
            WINDOW[0] = webview.create_window(APP, url, width=1200, height=800, min_size=(820, 560),
                                              background_color="#0a0d13")
            webview.start()
            srv.shutdown()
            return
        except Exception:
            log_error()
            WINDOW[0] = None
    browser = find_browser()
    if browser:
        proc = subprocess.Popen([browser, f"--app={url}",
                                 f"--user-data-dir={os.path.join(DATA_DIR, 'window')}",
                                 "--window-size=1200,800", "--no-first-run", "--no-default-browser-check",
                                 "--disable-features=Translate"])
        proc.wait()
        if time.time() - started > 8:  # window was really open and has now closed
            srv.shutdown()
            return
    else:
        webbrowser.open(url)
    while True:  # fallback: stop when the page stops sending heartbeats
        time.sleep(5)
        last = LAST_PING[0]
        if (last and time.time() - last > 90) or (not last and time.time() - started > 120):
            break
    srv.shutdown()


# ------------------------------------------------------------------ UI
HTML = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>VPS Manager</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Crect width='24' height='24' rx='6' fill='%233b82f6'/%3E%3Cpath d='M13 4L6 13.5h5L10 20l7-9.5h-5z' fill='white'/%3E%3C/svg%3E">
<style>
:root{--bg:#0a0d13;--side:#0e121a;--panel:#121722;--card:#141a25;--card2:#182030;--line:rgba(255,255,255,.07);
--text:#e7ecf3;--muted:#8a94a6;--dim:#5d6678;--accent:#3b82f6;--accent2:#6366f1;--green:#22c55e;--red:#ef4444;--amber:#f59e0b;
--r:14px;--ease:cubic-bezier(.2,.8,.2,1)}
*{box-sizing:border-box;margin:0;padding:0}
html,body{height:100%;background:var(--bg);color:var(--text);font:14px/1.45 "Segoe UI Variable Text","Segoe UI",Inter,system-ui,sans-serif;overflow:hidden}
button{font:inherit;color:inherit;border:0;background:none;cursor:pointer}
input,textarea{font:inherit;color:var(--text)}
svg{width:16px;height:16px;flex:none;stroke:currentColor;fill:none;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
::-webkit-scrollbar{width:10px}::-webkit-scrollbar-thumb{background:#232b3a;border-radius:10px;border:3px solid var(--bg)}
.app{display:grid;grid-template-columns:236px 1fr;height:100vh}

/* sidebar */
.side{background:var(--side);border-right:1px solid var(--line);display:flex;flex-direction:column;padding:18px 12px}
.brand{display:flex;align-items:center;gap:10px;padding:4px 10px 20px}
.logo{width:34px;height:34px;border-radius:10px;display:grid;place-items:center;background:linear-gradient(135deg,var(--accent),var(--accent2));box-shadow:0 6px 20px -6px rgba(59,130,246,.7)}
.logo svg{color:#fff;width:18px;height:18px}
.brand b{font-size:15px;letter-spacing:.2px}.brand small{display:block;color:var(--dim);font-size:11px}
.sec{color:var(--dim);font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:.8px;padding:16px 10px 6px}
.nav{display:flex;align-items:center;gap:10px;width:100%;padding:8px 10px;border-radius:9px;color:var(--muted);transition:background .15s,color .15s}
.nav:hover{background:rgba(255,255,255,.04);color:var(--text)}
.nav.on{background:rgba(59,130,246,.12);color:#cfe0ff}
.nav .n{margin-left:auto;font-size:11px;background:rgba(255,255,255,.06);padding:1px 7px;border-radius:20px;color:var(--muted)}
.nav .sw{width:8px;height:8px;border-radius:50%}
.spacer{flex:1}
.side .foot{font-size:11px;color:var(--dim);padding:10px;line-height:1.5}

/* main */
.main{display:flex;flex-direction:column;min-width:0}
.top{display:flex;align-items:center;gap:12px;padding:18px 28px;border-bottom:1px solid var(--line)}
.top h1{font-size:20px;font-weight:650;letter-spacing:-.2px}
.top .sub{color:var(--muted);font-size:12px}
.search{margin-left:auto;display:flex;align-items:center;gap:8px;background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:0 10px;width:300px;transition:border .15s,box-shadow .15s}
.search:focus-within{border-color:rgba(59,130,246,.6);box-shadow:0 0 0 3px rgba(59,130,246,.15)}
.search input{background:none;border:0;outline:0;padding:9px 0;flex:1}
.search svg{color:var(--dim)}
kbd{white-space:nowrap;font:11px Consolas,monospace;color:var(--dim);border:1px solid var(--line);border-radius:5px;padding:1px 5px}
.btn{display:inline-flex;align-items:center;gap:7px;padding:8px 14px;border-radius:10px;background:var(--panel);border:1px solid var(--line);font-weight:500;transition:transform .12s var(--ease),background .15s,border-color .15s,box-shadow .2s}
.btn:hover{background:#1a2131;border-color:rgba(255,255,255,.12)}
.btn:active{transform:scale(.96)}
.btn.pri{background:linear-gradient(135deg,var(--accent),var(--accent2));border-color:transparent;color:#fff;box-shadow:0 6px 18px -8px rgba(79,110,246,.9)}
.btn.pri:hover{filter:brightness(1.1)}
.btn.icon{padding:8px 9px}
.btn.danger{color:#ffb4b4}.btn.danger:hover{background:rgba(239,68,68,.15)}
.spin svg{animation:spin .9s linear infinite}
@keyframes spin{to{transform:rotate(360deg)}}

.content{flex:1;overflow:auto;padding:22px 28px 30px}
.summary{display:flex;gap:12px;margin-bottom:20px;flex-wrap:wrap}
.chip{display:flex;align-items:center;gap:10px;background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:10px 16px;min-width:130px}
.chip b{font-size:18px;font-weight:650}.chip span{color:var(--muted);font-size:12px}
.chip i{width:8px;height:8px;border-radius:50%}

.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(340px,1fr));gap:16px}
.card{position:relative;background:linear-gradient(180deg,var(--card2),var(--card));border:1px solid var(--line);border-radius:var(--r);padding:16px;transition:transform .2s var(--ease),border-color .2s,box-shadow .25s;overflow:hidden}
.card::before{content:"";position:absolute;inset:0 0 auto 0;height:2px;background:var(--c);opacity:.8}
.card:hover{transform:translateY(-3px);border-color:rgba(255,255,255,.13);box-shadow:0 18px 40px -18px rgba(0,0,0,.8),0 0 0 1px color-mix(in srgb,var(--c) 25%,transparent)}
.card.enter{animation:up .45s var(--ease) both;animation-delay:calc(var(--i)*45ms)}
@keyframes up{from{opacity:0;transform:translateY(12px)}to{opacity:1;transform:none}}
.ctop{display:flex;align-items:center;gap:12px}
.av{width:40px;height:40px;border-radius:11px;display:grid;place-items:center;font-weight:700;font-size:14px;color:#fff;background:linear-gradient(135deg,var(--c),color-mix(in srgb,var(--c) 55%,#000));flex:none}
.meta{min-width:0;flex:1}
.name{font-weight:650;font-size:15px;display:flex;align-items:center;gap:8px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tag{font-size:10.5px;font-weight:600;color:var(--muted);background:rgba(255,255,255,.06);padding:1px 8px;border-radius:20px}
.addr{font:12px "Cascadia Code",Consolas,monospace;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.pill{display:flex;align-items:center;gap:6px;font-size:12px;font-weight:600;padding:4px 10px;border-radius:20px;background:rgba(255,255,255,.05);color:var(--muted);flex:none}
.pill i{width:7px;height:7px;border-radius:50%;background:var(--dim)}
.pill.on{color:#86efac;background:rgba(34,197,94,.1)}.pill.on i{background:var(--green);box-shadow:0 0 0 3px rgba(34,197,94,.2)}
.pill.off{color:#fca5a5;background:rgba(239,68,68,.1)}.pill.off i{background:var(--red)}
.pill.wait i{animation:pulse 1s ease-in-out infinite}
@keyframes pulse{50%{opacity:.25}}
.stats{margin:16px 0 14px;display:grid;gap:9px;min-height:84px}
.bar{display:grid;grid-template-columns:38px 1fr 40px;align-items:center;gap:10px;font-size:12px}
.bar span{color:var(--muted)}.bar b{text-align:right;font-weight:600;font-variant-numeric:tabular-nums}
.track{height:6px;border-radius:6px;background:rgba(255,255,255,.06);overflow:hidden}
.track i{display:block;height:100%;width:0;border-radius:6px;background:linear-gradient(90deg,var(--accent),#60a5fa);transition:width .9s var(--ease)}
.track i.warn{background:linear-gradient(90deg,#d97706,var(--amber))}.track i.hot{background:linear-gradient(90deg,#dc2626,#f87171)}
.sfoot{font-size:11.5px;color:var(--dim);display:flex;gap:6px;align-items:center;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.sk{height:6px;border-radius:6px;background:linear-gradient(90deg,rgba(255,255,255,.04),rgba(255,255,255,.1),rgba(255,255,255,.04));background-size:200% 100%;animation:sh 1.2s linear infinite}
@keyframes sh{to{background-position:-200% 0}}
.note{font-size:12px;color:var(--dim);display:flex;align-items:center;gap:8px;height:84px;justify-content:center;border:1px dashed var(--line);border-radius:10px;text-align:center;padding:0 12px}
.note.err{color:#fca5a5;border-color:rgba(239,68,68,.25)}
.acts{display:flex;gap:8px}
.acts .btn{padding:7px 12px;font-size:13px}
.acts .btn.pri{flex:1;justify-content:center}
.notes{font-size:12px;color:var(--muted);margin-top:8px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}

.empty{text-align:center;padding:80px 20px;color:var(--muted)}
.empty .logo{margin:0 auto 16px;width:54px;height:54px;border-radius:16px}
.empty .logo svg{width:26px;height:26px}
.empty h2{color:var(--text);font-size:18px;margin-bottom:6px}

/* menu */
.menu{position:fixed;z-index:50;min-width:230px;max-height:calc(100vh - 16px);overflow:auto;background:#151b27;border:1px solid rgba(255,255,255,.1);border-radius:12px;padding:6px;box-shadow:0 20px 50px -10px rgba(0,0,0,.7);transform-origin:top right;animation:pop .16s var(--ease)}
@keyframes pop{from{opacity:0;transform:scale(.95) translateY(-4px)}}
.menu button{display:flex;align-items:center;gap:10px;width:100%;padding:8px 10px;border-radius:8px;color:#cdd5e1;text-align:left;font-size:13px}
.menu button:hover{background:rgba(255,255,255,.06);color:#fff}
.menu .lbl{font-size:10.5px;text-transform:uppercase;letter-spacing:.8px;color:var(--dim);padding:8px 10px 4px}
.menu hr{border:0;border-top:1px solid var(--line);margin:5px 4px}
.menu .del{color:#fca5a5}.menu .del:hover{background:rgba(239,68,68,.12)}
.menu code{margin-left:auto;font:11px Consolas,monospace;color:var(--dim);max-width:110px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}

/* modal */
.back{position:fixed;inset:0;z-index:60;background:rgba(5,8,13,.6);backdrop-filter:blur(6px);display:grid;place-items:center;animation:fade .2s ease}
@keyframes fade{from{opacity:0}}
.modal{width:min(560px,92vw);max-height:88vh;overflow:auto;background:#121824;border:1px solid rgba(255,255,255,.1);border-radius:18px;box-shadow:0 40px 80px -20px rgba(0,0,0,.8);animation:zoom .25s var(--ease)}
@keyframes zoom{from{opacity:0;transform:scale(.96) translateY(8px)}}
.mh{display:flex;align-items:center;justify-content:space-between;padding:20px 22px 6px}
.mh h3{font-size:17px}
.mb{padding:12px 22px;display:grid;gap:14px}
.row{display:grid;grid-template-columns:1fr 1fr;gap:12px}.row3{grid-template-columns:2fr 1fr}
label{display:grid;gap:6px;font-size:12px;color:var(--muted);font-weight:500}
.in{width:100%;background:#0d121b;border:1px solid var(--line);border-radius:10px;padding:9px 12px;outline:0;transition:border .15s,box-shadow .15s}
.in:focus{border-color:rgba(59,130,246,.6);box-shadow:0 0 0 3px rgba(59,130,246,.15)}
textarea.in{resize:vertical;min-height:60px}
.keyrow{display:flex;gap:8px}.keyrow .in{flex:1;font:12px Consolas,monospace}
.swatches{display:flex;gap:8px}
.swatches button{width:24px;height:24px;border-radius:50%;background:var(--c);transition:transform .15s;outline:2px solid transparent;outline-offset:2px}
.swatches button:hover{transform:scale(1.12)}.swatches button.on{outline-color:var(--c)}
.mf{display:flex;align-items:center;gap:10px;padding:14px 22px 20px}
.mf .grow{flex:1}
.test{font-size:12.5px;padding:10px 12px;border-radius:10px;display:none}
.test.show{display:block;animation:fade .2s}
.test.ok{background:rgba(34,197,94,.1);color:#86efac}.test.bad{background:rgba(239,68,68,.1);color:#fca5a5}.test.wait{background:rgba(255,255,255,.05);color:var(--muted)}
.seg{display:grid;grid-template-columns:1fr 1fr;gap:4px;background:#0d121b;border:1px solid var(--line);border-radius:12px;padding:4px}
.seg button{padding:9px;border-radius:9px;display:flex;align-items:center;justify-content:center;gap:8px;color:var(--muted);font-weight:600;transition:background .2s,color .2s}
.seg button.on{background:linear-gradient(135deg,var(--accent),var(--accent2));color:#fff}
.checks{display:flex;gap:18px;flex-wrap:wrap}
.checks label{display:flex;align-items:center;gap:8px;color:var(--text);font-size:13px;cursor:pointer}
.checks input{accent-color:var(--accent);width:15px;height:15px}
select.in{appearance:none;cursor:pointer;color:var(--text)}
select.in option{background:#121824;color:var(--text)}
.hide{display:none!important}
.type{font:600 10px "Segoe UI",sans-serif;letter-spacing:.5px;padding:1px 6px;border-radius:5px;margin-right:6px;background:rgba(59,130,246,.15);color:#93c5fd}
.type.rdp{background:rgba(168,85,247,.15);color:#d8b4fe}
.info{display:grid;gap:8px;font-size:12.5px}
.info div{display:flex;align-items:center;gap:10px;color:var(--muted)}
.info b{margin-left:auto;color:var(--text);font-weight:600}
.snip{display:grid;grid-template-columns:1fr 1.6fr auto;gap:8px;align-items:center}
.snip .in{padding:8px 10px}.snip .cmd{font:12px Consolas,monospace}

/* toast */
.toasts{position:fixed;right:20px;bottom:20px;z-index:80;display:grid;gap:8px}
.toast{display:flex;align-items:center;gap:10px;background:#18202e;border:1px solid rgba(255,255,255,.1);padding:11px 16px;border-radius:12px;box-shadow:0 14px 30px -10px rgba(0,0,0,.7);font-size:13px;animation:tin .3s var(--ease)}
.toast.out{animation:tout .25s ease forwards}
.toast i{width:8px;height:8px;border-radius:50%;background:var(--green)}.toast.bad i{background:var(--red)}
@keyframes tin{from{opacity:0;transform:translateY(10px) scale(.97)}}
@keyframes tout{to{opacity:0;transform:translateX(20px)}}
</style></head>
<body>
<div class="app">
  <aside class="side">
    <div class="brand"><div class="logo" id="logo"></div><div><b>VPS Manager</b><small>SSH &amp; RDP control centre</small></div></div>
    <div id="nav"></div>
    <div class="spacer"></div>
    <div class="sec">Tools</div>
    <button class="nav" data-tool="snippets"><span data-ic="code"></span>Snippets</button>
    <button class="nav" data-tool="import"><span data-ic="download"></span>Import ~/.ssh/config</button>
    <button class="nav" data-tool="folder"><span data-ic="folder"></span>Open data folder</button>
    <div class="foot" id="foot"></div>
  </aside>
  <main class="main">
    <div class="top">
      <div><h1 id="title">All hosts</h1><div class="sub" id="subtitle"></div></div>
      <div class="search"><span data-ic="search"></span><input id="q" placeholder="Search hosts…" autocomplete="off"><kbd>Ctrl K</kbd></div>
      <button class="btn icon" id="refresh" title="Refresh status (R)"><span data-ic="refresh"></span></button>
      <button class="btn pri" id="add"><span data-ic="plus"></span>New host</button>
    </div>
    <div class="content">
      <div class="summary" id="summary"></div>
      <div class="grid" id="grid"></div>
    </div>
  </main>
</div>
<div class="toasts" id="toasts"></div>

<script>
const T = new URLSearchParams(location.search).get('t');
const S = {servers:[], snippets:[], status:{}, stats:{}, view:'all', q:'', colors:[], first:true, dataDir:'', terminal:''};
const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const uid = () => (crypto.randomUUID ? crypto.randomUUID() : Math.random().toString(36).slice(2)).replace(/-/g,'');
async function api(p, b){
  const r = await fetch('/api/'+p, {method:'POST', headers:{'Content-Type':'application/json','X-Token':T}, body:JSON.stringify(b||{})});
  if(!r.ok) throw new Error('HTTP '+r.status);
  return r.json();
}

const P = {
  zap:'M13 2 3 14h9l-1 8 10-12h-9z', terminal:'M4 17l6-6-6-6M12 19h8',
  folder:'M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z',
  more:'M12 12h.01M19 12h.01M5 12h.01', edit:'M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z',
  copy:'M9 9h11v11H9zM5 15H4V4h11v1', trash:'M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14',
  plus:'M12 5v14M5 12h14', refresh:'M21 12a9 9 0 1 1-2.6-6.4L21 8M21 3v5h-5',
  search:'M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16zM21 21l-4.3-4.3', server:'M4 4h16v6H4zM4 14h16v6H4zM8 7h.01M8 17h.01',
  play:'M7 4l13 8-13 8z', download:'M12 3v12M7 10l5 5 5-5M5 21h14', code:'M16 18l6-6-6-6M8 6l-6 6 6 6',
  x:'M18 6 6 18M6 6l12 12', layers:'M12 2l10 5-10 5L2 7zM2 17l10 5 10-5M2 12l10 5 10-5',
  key:'M15 7a4 4 0 1 1-3.9 5H8v3H5v-3H3V9h8.1A4 4 0 0 1 15 7z', check:'M20 6 9 17l-5-5',
  wifi:'M5 12.5a10 10 0 0 1 14 0M8.5 16a5 5 0 0 1 7 0M12 19.5h.01', off:'M18 6 6 18M6 6l12 12',
  clock:'M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM12 6v6l4 2',
  monitor:'M3 4h18v12H3zM8 20h8M12 16v4', clip:'M9 4h6v3H9zM7 5H5v16h14V5h-2', drive:'M3 13h18v6H3zM5 13l2-8h10l2 8M7 16h.01'
};
const ic = n => `<svg viewBox="0 0 24 24"><path d="${P[n]||''}"/></svg>`;
function paintIcons(root=document){ root.querySelectorAll('[data-ic]').forEach(e=>{ e.outerHTML = ic(e.dataset.ic); }); }

/* ---------------- helpers ---------------- */
const initials = n => (n||'?').split(/[\s\-_.]+/).filter(Boolean).slice(0,2).map(w=>w[0]).join('').toUpperCase() || '?';
const groups = () => [...new Set(S.servers.map(s=>s.group).filter(Boolean))].sort();
const isOn = s => S.status[s.id]?.online === true;
const isOff = s => S.status[s.id]?.online === false;
const isRdp = s => s.type === 'rdp';
function sshCmd(s){
  if(isRdp(s)) return `mstsc /v:${s.host}${s.port && +s.port!==3389 ? ':'+s.port : ''}`;
  let c = 'ssh'; if(s.key) c += ` -i "${s.key}"`; if(s.port && +s.port!==22) c += ` -p ${s.port}`;
  return `${c} ${s.user||'root'}@${s.host}`;
}
function fmtUp(sec){ const d=Math.floor(sec/86400), h=Math.floor(sec%86400/3600), m=Math.floor(sec%3600/60);
  return d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m`; }
function filtered(){
  const q = S.q.trim().toLowerCase();
  return S.servers.filter(s => {
    if(S.view==='online' && !isOn(s)) return false;
    if(S.view==='offline' && !isOff(s)) return false;
    if(S.view==='ssh' && isRdp(s)) return false;
    if(S.view==='rdp' && !isRdp(s)) return false;
    if(S.view.startsWith('g:') && s.group !== S.view.slice(2)) return false;
    return !q || [s.name,s.host,s.user,s.group,s.notes].join(' ').toLowerCase().includes(q);
  });
}
function toast(msg, bad){
  const t = document.createElement('div'); t.className = 'toast'+(bad?' bad':''); t.innerHTML = `<i></i>${esc(msg)}`;
  $('#toasts').appendChild(t);
  setTimeout(()=>{ t.classList.add('out'); setTimeout(()=>t.remove(), 260); }, 2600);
}
async function copy(text){
  try{ await navigator.clipboard.writeText(text); }
  catch{ const a=document.createElement('textarea'); a.value=text; document.body.appendChild(a); a.select(); document.execCommand('copy'); a.remove(); }
  toast('Copied to clipboard');
}
const save = () => api('servers', {servers:S.servers});

/* ---------------- render ---------------- */
function renderNav(){
  const n = S.servers.length, on = S.servers.filter(isOn).length, off = S.servers.filter(isOff).length;
  const item = (v, icon, label, count, sw) => `<button class="nav ${S.view===v?'on':''}" data-view="${esc(v)}">
      ${sw ? `<span class="sw" style="background:${sw}"></span>` : ic(icon)}${esc(label)}<span class="n">${count}</span></button>`;
  let h = `<div class="sec">Hosts</div>` + item('all','server','All hosts',n) + item('online','wifi','Online',on,null) + item('offline','off','Offline',off,null)
    + `<div class="sec">Type</div>` + item('ssh','terminal','Linux · SSH',S.servers.filter(s=>!isRdp(s)).length) + item('rdp','monitor','Windows · RDP',S.servers.filter(isRdp).length);
  const gs = groups();
  if(gs.length){ h += `<div class="sec">Groups</div>`;
    gs.forEach(g => { const f = S.servers.find(s=>s.group===g); h += item('g:'+g,'',g,S.servers.filter(s=>s.group===g).length,f?.color||'#64748b'); }); }
  $('#nav').innerHTML = h;
}
function renderTop(){
  const v = S.view;
  $('#title').textContent = ({all:'All hosts',online:'Online',offline:'Offline',ssh:'Linux · SSH',rdp:'Windows · RDP'})[v] || v.slice(2);
  const list = filtered();
  $('#subtitle').textContent = `${list.length} host${list.length===1?'':'s'} · opens in ${S.terminal}`;
  const on = S.servers.filter(isOn), off = S.servers.filter(isOff);
  const ms = on.map(s=>S.status[s.id].ms).filter(x=>x!=null);
  const avg = ms.length ? Math.round(ms.reduce((a,b)=>a+b,0)/ms.length)+' ms' : '—';
  $('#summary').innerHTML = `
    <div class="chip"><i style="background:var(--accent)"></i><b>${S.servers.length}</b><span>Hosts</span></div>
    <div class="chip"><i style="background:var(--green)"></i><b>${on.length}</b><span>Online</span></div>
    <div class="chip"><i style="background:var(--red)"></i><b>${off.length}</b><span>Offline</span></div>
    <div class="chip"><i style="background:var(--amber)"></i><b>${avg}</b><span>Avg latency</span></div>`;
}
function statusHTML(s){
  const st = S.status[s.id];
  if(!st) return `<div class="pill wait"><i></i>Checking</div>`;
  if(st.online) return `<div class="pill on"><i></i>${st.ms} ms</div>`;
  return `<div class="pill off"><i></i>Offline</div>`;
}
function statsHTML(s){
  const st = S.status[s.id], x = S.stats[s.id];
  if(st && !st.online) return `<div class="note">${ic('off')} Host unreachable on port ${esc(s.port||(isRdp(s)?3389:22))}</div>`;
  if(isRdp(s)){ const o = s.rdp||{}, d = o.display||'full';
    return `<div class="info">
      <div>${ic('monitor')}Display<b>${d==='full'?'Full screen':d.replace('x',' × ')}${o.multimon?' · all monitors':''}</b></div>
      <div>${ic('clip')}Clipboard<b>${o.clipboard===false?'Off':'Shared'}</b></div>
      <div>${ic('drive')}Local drives<b>${o.drives?'Shared':'Off'}</b></div></div>
      <div class="sfoot">${ic('key')} Tick “Remember me” to save the password</div>`; }
  if(!st || !x || x.loading) return [0,1,2].map(()=>`<div class="bar"><span>&nbsp;</span><div class="sk"></div><b></b></div>`).join('') + `<div class="sfoot">&nbsp;</div>`;
  if(!x.ok) return `<div class="note err">${ic('key')} ${esc(x.error)}</div>`;
  const bar = (label, v, extra='') => `<div class="bar" title="${esc(extra)}"><span>${label}</span><div class="track"><i class="${v>85?'hot':v>65?'warn':''}" data-w="${v}"></i></div><b>${v}%</b></div>`;
  return bar('CPU', x.cpu, `load ${x.load} on ${x.cores} cores`) + bar('RAM', x.ram, `${(x.ramTotal/1024).toFixed(1)} GB total`) + bar('Disk', x.disk, 'root filesystem')
    + `<div class="sfoot">${ic('server')} ${esc(x.os)} · ${x.cores} vCPU · ${(x.ramTotal/1024).toFixed(1)} GB · ${ic('clock')} up ${fmtUp(x.uptime)}</div>`;
}
function cardInner(s){
  return `<div class="ctop"><div class="av">${esc(initials(s.name))}</div>
      <div class="meta"><div class="name">${esc(s.name)}${s.group?`<span class="tag">${esc(s.group)}</span>`:''}</div>
      <div class="addr"><span class="type ${isRdp(s)?'rdp':''}">${isRdp(s)?'RDP':'SSH'}</span>${isRdp(s) ? (s.user?esc(s.user)+' @ ':'')+esc(s.host)+':'+esc(s.port||3389) : esc(s.user||'root')+'@'+esc(s.host)+':'+esc(s.port||22)}</div></div>
      <div data-part="status">${statusHTML(s)}</div></div>
    ${s.notes?`<div class="notes">${esc(s.notes)}</div>`:''}
    <div class="stats" data-part="stats">${statsHTML(s)}</div>
    <div class="acts">
      <button class="btn pri" data-act="connect">${ic(isRdp(s)?'monitor':'terminal')}Connect</button>
      ${isRdp(s)?'':`<button class="btn" data-act="sftp" title="File transfer">${ic('folder')}SFTP</button>`}
      <button class="btn icon" data-act="menu" title="More">${ic('more')}</button>
    </div>`;
}
function grow(el){ requestAnimationFrame(()=>requestAnimationFrame(()=>el.querySelectorAll('[data-w]').forEach(i=>i.style.width=i.dataset.w+'%'))); }
function renderGrid(){
  const list = filtered(), g = $('#grid');
  if(!S.servers.length){ g.innerHTML = `<div class="empty" style="grid-column:1/-1"><div class="logo">${ic('server')}</div><h2>No hosts yet</h2><p>Add your first server or import your SSH config.</p><br><button class="btn pri" onclick="openHost()">${ic('plus')}New host</button></div>`; return; }
  if(!list.length){ g.innerHTML = `<div class="empty" style="grid-column:1/-1"><h2>Nothing here</h2><p>No hosts match this view.</p></div>`; return; }
  g.innerHTML = list.map((s,i)=>`<div class="card ${S.first?'enter':''}" style="--c:${esc(s.color||'#3b82f6')};--i:${i}" data-id="${s.id}">${cardInner(s)}</div>`).join('');
  S.first = false; grow(g);
}
function render(){ renderNav(); renderTop(); renderGrid(); }
function patch(id){
  const s = S.servers.find(x=>x.id===id); const c = document.querySelector(`.card[data-id="${id}"]`);
  renderNav(); renderTop();
  if(!s) return;
  if(!c){ if(filtered().includes(s)) renderGrid(); return; }
  if(!filtered().includes(s)){ renderGrid(); return; }
  c.querySelector('[data-part=status]').innerHTML = statusHTML(s);
  c.querySelector('[data-part=stats]').innerHTML = statsHTML(s);
  grow(c);
}

/* ---------------- status ---------------- */
async function checkOne(s, withStats=true){
  delete S.status[s.id]; patch(s.id);
  try{ S.status[s.id] = await api('check', {host:s.host, port:s.port}); } catch{ S.status[s.id] = {online:false}; }
  patch(s.id);
  if(withStats && S.status[s.id].online && !isRdp(s)) loadStats(s);
}
async function loadStats(s){
  S.stats[s.id] = {loading:true}; patch(s.id);
  try{ S.stats[s.id] = await api('stats', {server:s}); } catch(e){ S.stats[s.id] = {ok:false, error:String(e)}; }
  patch(s.id);
}
let busy = false;
async function refreshAll(){
  if(busy) return; busy = true; $('#refresh').classList.add('spin');
  await Promise.all(S.servers.map(s=>checkOne(s)));
  $('#refresh').classList.remove('spin'); busy = false;
}

/* ---------------- actions ---------------- */
async function launch(s, tool='ssh', cmd=null){
  const r = await api('launch', {server:s, tool, cmd});
  r.ok ? toast(`${isRdp(s)?'Remote Desktop':tool==='sftp'?'SFTP':'Connecting'} → ${s.name}${cmd?' · '+cmd:''}`) : toast(r.error, true);
}
function closeMenu(){ document.querySelector('.menu')?.remove(); }
function openMenu(s, btn){
  closeMenu();
  const m = document.createElement('div'); m.className = 'menu';
  m.innerHTML = (isRdp(s) ? `<button data-m="stats">${ic('refresh')}Check status</button>
     <button data-m="copy">${ic('copy')}Copy mstsc command</button>` :
    `<div class="lbl">Run snippet</div>` +
    (S.snippets.length ? S.snippets.map((n,i)=>`<button data-sn="${i}">${ic('play')}${esc(n.name)}<code>${esc(n.cmd)}</code></button>`).join('') : `<button data-m="snips">${ic('plus')}Add snippets…</button>`) +
    `<hr><button data-m="stats">${ic('refresh')}Refresh stats</button>
     <button data-m="copy">${ic('copy')}Copy SSH command</button>`) +
    `
     <button data-m="edit">${ic('edit')}Edit host</button>
     <button data-m="dup">${ic('layers')}Duplicate</button>
     <hr><button data-m="del" class="del">${ic('trash')}Delete</button>`;
  document.body.appendChild(m);
  const r = btn.getBoundingClientRect(), mh = m.offsetHeight, mw = m.offsetWidth;
  m.style.left = Math.max(8, Math.min(r.right - mw, innerWidth - mw - 8)) + 'px';
  let top = r.bottom + 6;
  if(top + mh > innerHeight - 8) top = (r.top - mh - 6 >= 8) ? r.top - mh - 6 : Math.max(8, innerHeight - mh - 8);
  m.style.top = top + 'px';
  m.onclick = e => {
    const b = e.target.closest('button'); if(!b) return; closeMenu();
    if(b.dataset.sn) return launch(s, 'ssh', S.snippets[+b.dataset.sn].cmd);
    ({ stats:()=>checkOne(s), copy:()=>copy(sshCmd(s)), edit:()=>openHost(s), snips:openSnippets,
       dup:()=>{ const d = {...s, id:uid(), name:s.name+' copy'}; S.servers.splice(S.servers.indexOf(s)+1,0,d); save(); render(); checkOne(d); toast('Duplicated'); },
       del:()=>confirmDelete(s) })[b.dataset.m]?.();
  };
}

/* ---------------- modals ---------------- */
function modal(html){
  closeModal(); const b = document.createElement('div'); b.className = 'back'; b.innerHTML = `<div class="modal">${html}</div>`;
  b.addEventListener('mousedown', e=>{ if(e.target===b) closeModal(); });
  document.body.appendChild(b); return b;
}
function closeModal(){ document.querySelector('.back')?.remove(); }

function openHost(s){
  const edit = !!s; s = s || {type:'ssh', name:'', host:'', port:22, user:'ubuntu', key:'', group:'', notes:'', color:S.colors[S.servers.length % S.colors.length]};
  let color = s.color || S.colors[0], type = s.type || 'ssh';
  const ro = s.rdp || {display:'full', clipboard:true, drives:false, multimon:false};
  const sizes = [['full','Full screen'],['2560x1440','2560 × 1440'],['1920x1080','1920 × 1080'],['1600x900','1600 × 900'],['1366x768','1366 × 768'],['1280x720','1280 × 720']];
  const b = modal(`
    <div class="mh"><h3>${edit?'Edit host':'New host'}</h3><button class="btn icon" data-x>${ic('x')}</button></div>
    <div class="mb">
      <div class="seg" id="f-type"><button data-t="ssh">${ic('terminal')}Linux · SSH</button><button data-t="rdp">${ic('monitor')}Windows · RDP</button></div>
      <div class="row"><label>Name<input class="in" id="f-name" value="${esc(s.name)}" placeholder="My server"></label>
        <label>Group<input class="in" id="f-group" value="${esc(s.group)}" placeholder="e.g. Cloud, Work" list="glist"><datalist id="glist">${groups().map(g=>`<option value="${esc(g)}">`).join('')}</datalist></label></div>
      <div class="row row3"><label>Host / IP<input class="in" id="f-host" value="${esc(s.host)}" placeholder="203.0.113.10"></label>
        <label>Port<input class="in" id="f-port" value="${esc(s.port||22)}"></label></div>
      <label>Username<input class="in" id="f-user" value="${esc(s.user)}" placeholder="ubuntu"></label>
      <label class="rdp-only">Display<select class="in" id="f-disp">${sizes.map(([v,l])=>`<option value="${v}" ${ro.display===v?'selected':''}>${l}</option>`).join('')}</select></label>
      <div class="checks rdp-only"><label><input type="checkbox" id="f-clip" ${ro.clipboard!==false?'checked':''}>Share clipboard</label>
        <label><input type="checkbox" id="f-drives" ${ro.drives?'checked':''}>Share my drives</label>
        <label><input type="checkbox" id="f-multi" ${ro.multimon?'checked':''}>Use all monitors</label></div>
      <label class="ssh-only">Private key file<div class="keyrow"><input class="in" id="f-key" value="${esc(s.key)}" placeholder="C:\\Users\\you\\.ssh\\key"><button class="btn" id="f-browse">${ic('key')}Browse</button></div></label>
      <label>Colour<div class="swatches" id="f-col">${S.colors.map(c=>`<button style="--c:${c}" data-c="${c}" class="${c===color?'on':''}"></button>`).join('')}</div></label>
      <label>Notes<textarea class="in" id="f-notes" placeholder="What runs on this server?">${esc(s.notes)}</textarea></label>
      <div class="test" id="f-test"></div>
    </div>
    <div class="mf"><button class="btn" id="f-try">${ic('zap')}Test connection</button><div class="grow"></div>
      <button class="btn" data-x>Cancel</button><button class="btn pri" id="f-save">${ic('check')}${edit?'Save':'Add host'}</button></div>`);
  const v = id => b.querySelector('#f-'+id).value.trim();
  const chk = id => b.querySelector('#f-'+id).checked;
  const data = () => { const d = {...s, type, name:v('name'), host:v('host'), port:parseInt(v('port'))||(type==='rdp'?3389:22), user:v('user'), key:v('key'), group:v('group'), notes:v('notes'), color};
    if(type==='rdp'){ d.key=''; d.rdp = {display:v('disp'), clipboard:chk('clip'), drives:chk('drives'), multimon:chk('multi')}; }
    else { d.user = d.user || 'root'; delete d.rdp; }
    return d; };
  const setType = t => { const prev = type; type = t;
    b.querySelectorAll('#f-type button').forEach(x=>x.classList.toggle('on', x.dataset.t===t));
    b.querySelectorAll('.rdp-only').forEach(x=>x.classList.toggle('hide', t!=='rdp'));
    b.querySelectorAll('.ssh-only').forEach(x=>x.classList.toggle('hide', t==='rdp'));
    const port = b.querySelector('#f-port'), user = b.querySelector('#f-user');
    if(prev!==t){ if(t==='rdp' && port.value==='22') port.value='3389'; if(t==='ssh' && port.value==='3389') port.value='22';
      if(t==='rdp' && user.value==='ubuntu') user.value=''; if(t==='ssh' && !user.value) user.value='ubuntu'; }
    user.placeholder = t==='rdp' ? 'Administrator  (optional)' : 'ubuntu';
    b.querySelector('#f-test').className = 'test'; };
  b.querySelector('#f-type').onclick = e => { const x = e.target.closest('[data-t]'); if(x){ e.preventDefault(); setType(x.dataset.t); } };
  setType(type);
  b.querySelectorAll('[data-x]').forEach(x=>x.onclick = closeModal);
  b.querySelector('#f-col').onclick = e => { const c = e.target.dataset.c; if(!c) return; color = c;
    b.querySelectorAll('#f-col button').forEach(x=>x.classList.toggle('on', x.dataset.c===c)); };
  b.querySelector('#f-browse').onclick = async e => { e.preventDefault(); const r = await api('browse'); if(r.path) b.querySelector('#f-key').value = r.path; };
  b.querySelector('#f-try').onclick = async () => {
    const t = b.querySelector('#f-test'), d = data();
    if(!d.host){ t.className='test show bad'; t.textContent='Enter a host first.'; return; }
    t.className = 'test show wait'; t.textContent = 'Connecting…';
    if(type==='rdp'){ const c = await api('check', {host:d.host, port:d.port});
      t.className = 'test show ' + (c.online?'ok':'bad');
      t.textContent = c.online ? `✓ Remote Desktop port ${d.port} is open (${c.ms} ms)` : `✗ Can't reach ${d.host} on port ${d.port}. Is RDP enabled and the firewall open?`; return; }
    const r = await api('stats', {server:d});
    t.className = 'test show ' + (r.ok?'ok':'bad');
    t.textContent = r.ok ? `✓ Connected — ${r.os}, ${r.cores} vCPU, RAM ${r.ram}% used, up ${fmtUp(r.uptime)}` : '✗ ' + r.error;
  };
  b.querySelector('#f-save').onclick = () => {
    const d = data();
    if(!d.name || !d.host){ toast('Name and host are required', true); return; }
    if(edit){ S.servers[S.servers.findIndex(x=>x.id===s.id)] = d; } else { d.id = uid(); S.servers.push(d); }
    save(); closeModal(); delete S.stats[d.id]; render(); checkOne(d); toast(edit?'Host saved':'Host added');
  };
  b.addEventListener('keydown', e=>{ if(e.key==='Enter' && e.target.tagName==='INPUT') b.querySelector('#f-save').click(); });
  setTimeout(()=>b.querySelector('#f-name').focus(), 50);
}
function confirmDelete(s){
  const b = modal(`<div class="mh"><h3>Delete “${esc(s.name)}”?</h3></div>
    <div class="mb" style="color:var(--muted)">This only removes it from VPS Manager. Your server and key file are not touched.</div>
    <div class="mf"><div class="grow"></div><button class="btn" data-x>Cancel</button><button class="btn danger" id="d-yes">${ic('trash')}Delete</button></div>`);
  b.querySelector('[data-x]').onclick = closeModal;
  b.querySelector('#d-yes').onclick = () => { S.servers = S.servers.filter(x=>x.id!==s.id); save(); closeModal(); render(); toast('Host deleted'); };
}
function openSnippets(){
  let list = S.snippets.map(x=>({...x}));
  const b = modal(`<div class="mh"><h3>Snippets</h3><button class="btn icon" data-x>${ic('x')}</button></div>
    <div class="mb"><div style="color:var(--muted);font-size:12.5px">Quick commands you can run on any host from its ⋯ menu. The terminal stays open afterwards.</div><div id="sn" style="display:grid;gap:8px"></div>
    <button class="btn" id="sn-add" style="justify-self:start">${ic('plus')}Add snippet</button></div>
    <div class="mf"><div class="grow"></div><button class="btn" data-x>Cancel</button><button class="btn pri" id="sn-save">${ic('check')}Save</button></div>`);
  const draw = () => { b.querySelector('#sn').innerHTML = list.map((x,i)=>`<div class="snip">
      <input class="in" data-i="${i}" data-k="name" value="${esc(x.name)}" placeholder="Name">
      <input class="in cmd" data-i="${i}" data-k="cmd" value="${esc(x.cmd)}" placeholder="command">
      <button class="btn icon danger" data-del="${i}">${ic('trash')}</button></div>`).join(''); };
  draw();
  b.querySelector('#sn').oninput = e => { const t = e.target; if(t.dataset.i) list[+t.dataset.i][t.dataset.k] = t.value; };
  b.querySelector('#sn').onclick = e => { const d = e.target.closest('[data-del]'); if(d){ list.splice(+d.dataset.del,1); draw(); } };
  b.querySelector('#sn-add').onclick = () => { list.push({name:'', cmd:''}); draw(); b.querySelector('#sn .snip:last-child input').focus(); };
  b.querySelectorAll('[data-x]').forEach(x=>x.onclick = closeModal);
  b.querySelector('#sn-save').onclick = async () => { S.snippets = list.filter(x=>x.name.trim() && x.cmd.trim()); await api('snippets',{snippets:S.snippets}); closeModal(); toast('Snippets saved'); };
}

/* ---------------- events ---------------- */
$('#grid').addEventListener('click', e => {
  const b = e.target.closest('[data-act]'); if(!b) return;
  const s = S.servers.find(x=>x.id===b.closest('.card').dataset.id);
  if(b.dataset.act==='connect') launch(s);
  if(b.dataset.act==='sftp') launch(s, 'sftp');
  if(b.dataset.act==='menu'){ e.stopPropagation(); openMenu(s, b); }
});
$('#grid').addEventListener('dblclick', e => { const c = e.target.closest('.card'); if(c && !e.target.closest('button')) launch(S.servers.find(x=>x.id===c.dataset.id)); });
$('#nav').addEventListener('click', e => { const b = e.target.closest('[data-view]'); if(b){ S.view = b.dataset.view; S.first = true; render(); } });
document.querySelectorAll('[data-tool]').forEach(b => b.onclick = async () => {
  const t = b.dataset.tool;
  if(t==='snippets') openSnippets();
  if(t==='folder') api('folder');
  if(t==='import'){
    const r = await api('import'); if(r.error){ toast(r.error, true); return; }
    const fresh = r.servers.filter(n=>!S.servers.some(x=>x.host===n.host && x.user===n.user));
    fresh.forEach((n,i)=>{ n.id = uid(); n.notes=''; n.color = S.colors[(S.servers.length+i) % S.colors.length]; S.servers.push(n); });
    if(fresh.length){ save(); render(); fresh.forEach(s=>checkOne(s)); }
    toast(fresh.length ? `Imported ${fresh.length} host${fresh.length>1?'s':''}` : 'Nothing new to import');
  }
});
$('#add').onclick = () => openHost();
$('#refresh').onclick = refreshAll;
$('#q').addEventListener('input', e => { S.q = e.target.value; renderTop(); renderGrid(); });
$('#q').addEventListener('keydown', e => { if(e.key==='Enter'){ const f = filtered()[0]; if(f) launch(f); } });
document.addEventListener('click', e => { if(!e.target.closest('.menu')) closeMenu(); });
document.querySelector('.content').addEventListener('scroll', closeMenu);
document.addEventListener('keydown', e => {
  const typing = /INPUT|TEXTAREA/.test(document.activeElement.tagName);
  if((e.ctrlKey && e.key.toLowerCase()==='k') || (e.key==='/' && !typing)){ e.preventDefault(); $('#q').focus(); $('#q').select(); }
  else if(e.key==='Escape'){ if(document.querySelector('.menu')) closeMenu(); else if(document.querySelector('.back')) closeModal(); else { $('#q').value=''; S.q=''; $('#q').blur(); renderTop(); renderGrid(); } }
  else if(!typing && !document.querySelector('.back')){
    if(e.key==='n'){ e.preventDefault(); openHost(); }
    if(e.key==='r'){ e.preventDefault(); refreshAll(); }
  }
});

/* ---------------- boot ---------------- */
(async () => {
  $('#logo').innerHTML = ic('zap'); paintIcons();
  const st = await api('state');
  Object.assign(S, {servers:st.servers, snippets:st.snippets, colors:st.colors, dataDir:st.dataDir, terminal:st.terminal});
  $('#foot').innerHTML = `Shortcuts: <kbd>Ctrl K</kbd> search · <kbd>N</kbd> new · <kbd>R</kbd> refresh<br>Enter in search connects to the first match`;
  render(); refreshAll();
  setInterval(()=>api('ping').catch(()=>{}), 5000); api('ping');
  setInterval(refreshAll, 120000);
})();
</script>
</body></html>
"""

if __name__ == "__main__":
    try:
        main()
    except Exception:
        log_error()
        raise
