"""solarvfd server: polls Home Assistant, serves the page and /api/state.

Stdlib only. The HA token stays on this side; the browser never sees it.

  python3 -m solarvfd.server                 # live, config from ~/.config/solarvfd/solarvfd.env
  python3 -m solarvfd.server --fixture F     # replay a captured snapshot (no HA access)
"""
from __future__ import annotations

import argparse
import json
import os
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import model

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
CONF_DIR = Path(os.environ.get("SOLARVFD_CONF", Path.home() / ".config" / "solarvfd"))
STATES_EVERY = 15
HISTORY_EVERY = 300


def load_env(path: Path) -> dict:
    env = {}
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def load_cfg() -> dict:
    env = load_env(CONF_DIR / "solarvfd.env")
    env.update({k: v for k, v in os.environ.items() if k.startswith(("HA_", "SOLARVFD_"))})
    names_file = CONF_DIR / "names.json"
    names = json.loads(names_file.read_text()) if names_file.exists() else {}
    return {
        "ha_url": env.get("HA_URL", "").rstrip("/"),
        "ha_token": env.get("HA_TOKEN", ""),
        "rated_w": float(env.get("SOLARVFD_RATED_W", 300)),
        "port": int(env.get("SOLARVFD_PORT", 8077)),
        "names": names,
        "fixture": env.get("SOLARVFD_FIXTURE") or None,  # demo/replay instead of live HA
    }


def short_error(e: Exception) -> str:
    """One short line for the screen banner (it fits ~34 characters)."""
    import re
    import urllib.error
    if isinstance(e, urllib.error.HTTPError):
        return {401: "TOKEN REJECTED (401)", 403: "ACCESS DENIED (403)"}.get(e.code, f"HTTP {e.code}")
    msg = str(getattr(e, "reason", None) or e) or type(e).__name__
    msg = re.sub(r"\[Errno -?\d+\]\s*", "", msg)
    return msg[:34]


class HA:
    def __init__(self, url, token):
        self.url, self.token = url, token

    def get(self, path, timeout=10):
        req = urllib.request.Request(self.url + path, headers={"Authorization": "Bearer " + self.token})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)

    def states(self):
        return self.get("/api/states")

    def history(self, ids, start, end):
        q = urllib.parse.quote
        path = (f"/api/history/period/{q(start.isoformat())}?filter_entity_id={','.join(ids)}"
                f"&end_time={q(end.isoformat())}&minimal_response&no_attributes")
        return {series[0]["entity_id"]: series for series in self.get(path, timeout=30) if series}


class Poller(threading.Thread):
    """Keeps the last good snapshot; errors are reported, never fatal."""

    def __init__(self, cfg):
        super().__init__(daemon=True)
        self.cfg, self.ha = cfg, HA(cfg["ha_url"], cfg["ha_token"])
        self.lock = threading.Lock()
        self.states, self.hist = None, {}
        self.ok_at, self.error, self.error_since = None, None, None
        self.hist_at = 0.0
        self.hist_day = None

    def run(self):
        while self.cfg.get("lat") is None:
            try:
                c = self.ha.get("/api/config")
                self.cfg["lat"], self.cfg["lon"] = c["latitude"], c["longitude"]
            except Exception:  # noqa: BLE001 - retried; sun.sun elevation still works without it
                break
        while True:
            self.tick()
            time.sleep(STATES_EVERY)

    def tick(self):
        now = datetime.now().astimezone()
        if not self.ha.url or not self.ha.token:
            with self.lock:
                self.error = "NO HA_URL/HA_TOKEN IN SOLARVFD.ENV"
                self.error_since = self.error_since or now
            return
        try:
            states = self.ha.states()
            hist = None
            if time.monotonic() - self.hist_at > HISTORY_EVERY or self.hist_day != now.date():
                ids = [s["entity_id"] for s in states if s["entity_id"].startswith(model.INVERTER_PREFIX)]
                hist = self.ha.history(ids, *model.since_midnight(now))
                self.hist_at, self.hist_day = time.monotonic(), now.date()
            with self.lock:
                self.states = states
                if hist is not None:
                    self.hist = hist
                self.ok_at, self.error, self.error_since = now, None, None
        except Exception as e:  # noqa: BLE001 - shown on screen
            with self.lock:
                self.error = short_error(e)
                self.error_since = self.error_since or now

    def snapshot(self):
        now = datetime.now().astimezone()
        with self.lock:
            states, hist = self.states, self.hist
            ok_at, err, err_since = self.ok_at, self.error, self.error_since
        out = model.build(states or [], hist, now, self.cfg) if states else {"now": now.isoformat(), "panels": [], "envoy": {"present": False}}
        out["ha"] = {
            "ok": err is None and states is not None,
            "error": err or (None if states else "WAITING FOR HOME ASSISTANT"),
            "error_since": err_since.isoformat() if err_since else None,
            "ok_at": ok_at.isoformat() if ok_at else None,
        }
        return out


class Fixture:
    def __init__(self, path, cfg):
        path = Path(path) if Path(path).is_absolute() else ROOT / path
        self.d = json.loads(path.read_text())
        self.cfg = cfg

    def start(self):
        pass

    def snapshot(self):
        now = datetime.fromisoformat(self.d["now"])
        cfg = dict(self.cfg, lat=self.d.get("lat"), lon=self.d.get("lon"))
        out = model.build(self.d["states"], self.d["history"], now, cfg)
        out["ha"] = {"ok": not self.d.get("ha_error"), "error": self.d.get("ha_error"),
                     "error_since": self.d["now"] if self.d.get("ha_error") else None, "ok_at": self.d["now"]}
        out["fixture"] = Path(self.d.get("name", "fixture")).name
        return out


def make_handler(source):
    class H(SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=str(WEB), **k)

        def log_message(self, *a):
            pass

        def end_headers(self):
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

        def do_GET(self):
            if self.path.split("?")[0] == "/api/state":
                body = json.dumps(source.snapshot()).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            super().do_GET()

    return H


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fixture")
    ap.add_argument("--port", type=int)
    ap.add_argument("--bind", default="127.0.0.1")
    a = ap.parse_args()
    cfg = load_cfg()
    fixture = a.fixture or cfg.get("fixture")
    src = Fixture(fixture, cfg) if fixture else Poller(cfg)
    src.start()
    port = a.port or cfg["port"]
    print(f"solarvfd on http://{a.bind}:{port}", flush=True)
    ThreadingHTTPServer((a.bind, port), make_handler(src)).serve_forever()


if __name__ == "__main__":
    main()
