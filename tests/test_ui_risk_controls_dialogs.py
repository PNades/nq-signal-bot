"""KILL and FLAT ALL work on the first click with any dialog open (pages/shell.md: "Nothing ever covers the top bar's
right end; dialogs open below it in z-order except the kill confirm"; owner 2026-11-30, design pass finding 7).

A real browser: the synthetic panel is served on a free 127.0.0.1 port from a temporary data root (the panel's own
build if it is current, else a fresh Vite build into a temporary folder), and `ui/web/scripts/risk_controls_check.mjs`
opens each kind of dialog (a Radix dialog, the ? sheet, the Ctrl K palette) at 1024 and 1440 px, checks nothing covers
KILL / FLAT ALL, and clicks each once: FLAT ALL must post its action, KILL must open its confirm, whose KILL posts.
Before step 22 the actions send nothing and are logged; the log is read back here. Like the type check, a machine
without Node, `ui/web/node_modules` (`uv run nqbot ui build`) or Playwright's Chromium (`npx playwright install
chromium` in ui/web) fails with the fix rather than skipping."""
from __future__ import annotations

import json
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

import pytest

from nqbot.config import load_features, load_settings
from nqbot.storage import read_jsonl
from nqbot.ui import spa
from nqbot.ui.app import PanelConfig, create_app
from nqbot.ui.serve import bind

WEB = Path(__file__).resolve().parents[1] / "ui" / "web"
VITE = WEB / "node_modules" / "vite" / "bin" / "vite.js"
CHECK = WEB / "scripts" / "risk_controls_check.mjs"
BUILD_TIMEOUT_SEC = 600
CHECK_TIMEOUT_SEC = 600

pytestmark = pytest.mark.slow


def _web_dir(node: str, tmp_path: Path) -> Path:
    """The panel's own build when it is current; else a Vite build of the sources into a temporary folder, served
    from a web folder whose build record matches it (the temporary folder has no sources of its own)."""
    if spa.spa_state(WEB).ok:
        return WEB
    web = tmp_path / "web"
    r = subprocess.run([node, str(VITE), "build", "--outDir", str(web / "dist"), "--emptyOutDir"], cwd=WEB,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=BUILD_TIMEOUT_SEC)
    assert r.returncode == 0, f"vite build failed ({r.returncode}):\n{r.stdout[-3000:]}{r.stderr[-3000:]}"
    (web / "dist" / spa.BUILD_INFO).write_text(json.dumps({"ok": True, "digest": spa.source_digest(web)}), encoding="utf-8")
    return web


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_kill_and_flat_all_work_over_every_dialog(paths, tmp_path):
    import uvicorn

    node = shutil.which("node")
    if node is None:
        pytest.fail("Node isn't on PATH: install Node, then `uv run nqbot ui build` (this browser check needs it)")
    if not VITE.is_file() or not (WEB / "node_modules" / "playwright").is_dir():
        pytest.fail(f"{WEB / 'node_modules'} is incomplete: run `uv run nqbot ui build` (npm ci) first")
    web = _web_dir(node, tmp_path)
    port = _free_port()
    cfg = PanelConfig(port=port, paths_fn=lambda: paths, synthetic=True, settings=load_settings(), features=load_features(),
                      web_dir=web)
    server = uvicorn.Server(uvicorn.Config(create_app(cfg), log_level="warning", access_log=False, lifespan="off"))
    sock = bind(port)
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        assert server.started, "the panel didn't start"
        r = subprocess.run([node, str(CHECK), f"http://127.0.0.1:{port}"], cwd=WEB, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=CHECK_TIMEOUT_SEC)
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        sock.close()
    out = r.stdout + r.stderr
    if "Executable doesn't exist" in out:
        pytest.fail("Playwright's Chromium isn't installed: run `npx playwright install chromium` in ui/web\n" + out[-2000:])
    cases = [json.loads(line) for line in r.stdout.splitlines() if line.startswith("{")]
    assert r.returncode == 0 and len(cases) == 12, f"risk_controls_check failed ({r.returncode}):\n{out[-4000:]}"
    assert all(c["ok"] and c["hitsControl"] for c in cases), out
    # every click arrived: 6 FLAT ALL and 6 confirmed KILL, logged (before step 22 nothing is sent)
    logged = [e["action"] for e in read_jsonl(paths.log_dir / "ui_actions.jsonl")]
    assert logged.count("flat") == 6 and logged.count("kill") == 6, logged
