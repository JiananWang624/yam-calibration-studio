"""Launch the local Viser tunnel outside a console. Never restart motor control."""
import ctypes
import datetime
import http.client
import os
from pathlib import Path
import subprocess
import time
import webbrowser

HERE = Path(__file__).resolve().parent
LOG = Path(os.environ["LOCALAPPDATA"]) / "YAM" / "viser.log"
URL = "http://localhost:8080/"


def available():
    conn = http.client.HTTPConnection("127.0.0.1", 8080, timeout=1)
    try:
        conn.request("GET", "/")
        response = conn.getresponse()
        return response.status == 200 and b"<title>Viser</title>" in response.read(65536)
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def main():
    if available():
        webbrowser.open(URL)
        return
    LOG.parent.mkdir(exist_ok=True, parents=True)
    with LOG.open("a", encoding="utf-8") as log:
        print(datetime.datetime.now().isoformat(), "Starting Viser", file=log, flush=True)
        child = subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-File", str(HERE / "viser.ps1")],
            cwd=HERE.parents[1], stdin=subprocess.DEVNULL, stdout=log,
            stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
        print("PowerShell PID", child.pid, file=log, flush=True)
        for _ in range(60):
            if child.poll() is not None:
                break
            if available():
                webbrowser.open(URL)
                break
            time.sleep(.3)
        else:
            raise RuntimeError("Viser did not respond. Check the SSH session before retrying.")
        code = child.wait()
        print(datetime.datetime.now().isoformat(), "Exit", code, file=log, flush=True)
        if code and not available():
            raise RuntimeError("Viser exited. Check the direct link and CAN status.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        ctypes.windll.user32.MessageBoxW(None, f"{exc}\n{LOG}", "YAM Viser", 16)
