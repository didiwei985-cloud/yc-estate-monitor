"""Run browser checks against an isolated, ephemeral demo instance."""
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.request import urlopen

root = Path(__file__).resolve().parents[1]
assert (root / "frontend/dist/index.html").is_file(), "Run make setup first"
with TemporaryDirectory() as data:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    env = dict(os.environ, ESTATE_TEST_URL=url, ESTATE_DATA_DIR=data,
               ESTATE_FRONTEND_DIR=str(root / "frontend/dist"),
               ESTATE_ALLOW_LIVE="0", ESTATE_SCHEDULER="0")
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app",
                               "--host", "127.0.0.1", "--port", str(port), "--no-access-log"],
                              cwd=root, env=env)
    try:
        for _ in range(100):
            if server.poll() is not None:
                raise RuntimeError("Test server exited")
            try:
                with urlopen(url + "/", timeout=2) as response:
                    assert response.status == 200
                break
            except OSError:
                time.sleep(0.15)
        else:
            raise RuntimeError("Test server unavailable")
        subprocess.run(["pnpm", "exec", "playwright", "test", "--reporter=list"],
                       cwd=root / "frontend", check=True, env=env)
    finally:
        server.terminate()
        server.wait(timeout=10)
