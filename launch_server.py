# Copyright 2024-2026 AlexB-fr
# SPDX-License-Identifier: Apache-2.0
# Original source: https://github.com/AlexB-fr/IndexAuto
import subprocess, os, time, sys, socket, webbrowser
from pathlib import Path

PORT = 17999
BASE_DIR = Path(__file__).resolve().parent
SERVER = BASE_DIR / "web_interface_final.py"
_pythonw = Path(sys.executable).with_name("pythonw.exe")
PYTHONW = str(_pythonw) if _pythonw.exists() else sys.executable

# 1. Kill anything on PORT
out = subprocess.check_output(['netstat','-ano'], text=True)
for line in out.splitlines():
    if f':{PORT}' in line and 'LISTEN' in line:
        pid = int(line.strip().split()[-1])
        try:
            os.kill(pid, 9)
            print(f"Ancien serveur (PID {pid}) tué")
        except:
            pass
        time.sleep(1)

# 2. Wait for port to be free
for _ in range(10):
    out = subprocess.check_output(['netstat','-ano'], text=True)
    if not any(f':{PORT}' in line and 'LISTEN' in line for line in out.splitlines()):
        break
    time.sleep(0.5)

# 3. Start server
proc = subprocess.Popen([PYTHONW, str(SERVER)], creationflags=subprocess.CREATE_NO_WINDOW)
print(f"Serveur démarré (PID {proc.pid})")

# 4. Wait for server to respond
for i in range(20):
    time.sleep(1)
    try:
        s = socket.socket()
        s.settimeout(2)
        s.connect(('localhost', PORT))
        s.send(b'GET / HTTP/1.0\r\nHost: localhost\r\n\r\n')
        resp = s.recv(1024)
        s.close()
        if b'200 OK' in resp:
            print(f"Serveur prêt après {i+1}s")
            break
        elif b'static/script.js' in resp:
            print("Serveur prêt")
            break
    except:
        pass

# 5. Open browser
try:
    webbrowser.open(f'http://localhost:{PORT}/')
    print("Navigateur ouvert")
except:
    pass

print("Fait.")
