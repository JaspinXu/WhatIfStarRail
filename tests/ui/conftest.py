"""A real browser, for what is a matter of layout: the overlay's panel and the website."""
import html
import http.server
import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest


def browser():
    folders = [os.environ.get(name, "") for name in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA")]
    places = [Path(f) / rest for f in folders if f for rest in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe")]
    found = next((str(p) for p in places if p.is_file()), None)
    return found or next(filter(None, map(shutil.which, ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"))), None)


@pytest.fixture(scope="session")
def drive(tmp_path_factory):
    """``drive(folder, script)`` runs the script in a page of its own, next to the files of ``folder``.

    The script opens the pages it wants in iframes and calls ``tell(value)`` once; that value comes back, and
    with it the addresses the server did not have. ``--virtual-time-budget`` lets typing and waiting pass in no time;
    what takes real time (decoding a picture) gets some from ``fetch("moment")``: that clock stands still meanwhile.
    """
    program = browser()
    if not program:
        assert not os.environ.get("CI"), "the runners bring a browser: this must not be skipped there"
        pytest.skip("needs Edge or Chrome")

    def run(folder, script):
        page = ('<!doctype html><meta charset="utf-8"><body><pre id="result"></pre><script>\n'
                "const tell = (value) => { document.getElementById('result').textContent = JSON.stringify(value); };\n"
                f"{script}</script>").encode()
        missing = []

        class Handler(http.server.SimpleHTTPRequestHandler):
            def __init__(self, *args):
                super().__init__(*args, directory=str(folder))

            def do_GET(self):
                if self.path not in ("/drive.html", "/moment"):
                    super().do_GET()
                    return
                if self.path == "/moment":
                    time.sleep(0.05)
                self.send_response(200)
                self.send_header("content-type", "text/html; charset=utf-8")
                self.send_header("content-length", str(len(page)))
                self.end_headers()
                self.wfile.write(page)

            def log_message(self, *args):
                pass

            def log_error(self, *args):
                missing.append(self.path)

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            done = subprocess.run(
                [program, "--headless=new", f"--user-data-dir={tmp_path_factory.mktemp('profile')}", "--no-first-run",
                 "--window-size=1500,950", "--virtual-time-budget=600000", "--dump-dom",
                 f"http://127.0.0.1:{server.server_port}/drive.html"],
                capture_output=True, timeout=180)
        finally:
            server.shutdown()
        found = re.search(r'<pre id="result">(.*?)</pre>', done.stdout.decode("utf-8", "replace"), re.S)
        assert found and found[1], f"the page never finished: {done.stderr.decode('utf-8', 'replace')[-800:]}"
        return json.loads(html.unescape(found[1])), [m for m in missing if m != "/favicon.ico"]

    return run
