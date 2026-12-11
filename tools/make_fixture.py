"""Capture a replayable fixture from Home Assistant at a past moment today.

Runs on a dev machine with an HA token (never on the display). Rebuilds what
/api/states looked like at --at from history, plus history from midnight to then.

  HA_URL=... HA_TOKEN=... python3 tools/make_fixture.py --at 12:30 -o fixtures/noon.json
  ... --fault 100000001234=0      # force a panel's watts (demo an error card)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from solarvfd import model  # noqa: E402
from solarvfd.server import HA  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--at", required=True, help="HH:MM local time today, or full ISO")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--fault", action="append", default=[], help="SERIAL=WATTS or SERIAL=unavailable")
    ap.add_argument("--ha-error", help="simulate HA being unreachable with this message")
    a = ap.parse_args()

    ha = HA(os.environ["HA_URL"].rstrip("/"), os.environ["HA_TOKEN"])
    now = datetime.now().astimezone()
    at = (datetime.fromisoformat(a.at) if "T" in a.at else
          now.replace(hour=int(a.at[:2]), minute=int(a.at[3:5]), second=0, microsecond=0))
    if at.tzinfo is None:
        at = at.astimezone()

    live = ha.states()
    ids = [s["entity_id"] for s in live
           if s["entity_id"].startswith(model.INVERTER_PREFIX) or s["entity_id"].startswith("sensor.envoy_")]
    start, _ = model.since_midnight(at)
    hist = ha.history(ids + ["sun.sun"], start, at)
    # sun.sun needs attributes (elevation), so fetch it without minimal_response
    import urllib.parse
    q = urllib.parse.quote
    sun = ha.get(f"/api/history/period/{q(start.isoformat())}?filter_entity_id=sun.sun"
                 f"&end_time={q(at.isoformat())}&significant_changes_only=0")
    sun_last = sun[0][-1] if sun and sun[0] else None

    states = []
    for eid, series in hist.items():
        if eid == "sun.sun":
            continue
        last = series[-1]
        t = last.get("last_changed") or series[0].get("last_changed")
        attrs = next((s["attributes"] for s in live if s["entity_id"] == eid), {})
        # HA bumps last_reported on every poll even when the value is unchanged; history
        # doesn't keep that, so a non-zero reading is treated as reported ~2 min before --at.
        rep = t
        try:
            if float(last["state"]) > 0:
                rep = max(datetime.fromisoformat(t), at - timedelta(minutes=2)).isoformat()
        except ValueError:
            pass
        states.append({"entity_id": eid, "state": last["state"], "attributes": attrs,
                       "last_changed": t, "last_updated": t, "last_reported": rep})
    if sun_last:
        states.append(sun_last)

    for f in a.fault:
        serial, val = f.split("=")
        for s in states:
            if s["entity_id"] == model.INVERTER_PREFIX + serial:
                s["state"] = val

    inv_hist = {k: v for k, v in hist.items() if k.startswith(model.INVERTER_PREFIX)}
    conf = ha.get("/api/config")
    out = {"name": Path(a.out).stem, "now": at.isoformat(), "states": states, "history": inv_hist,
           "lat": round(conf["latitude"], 1), "lon": round(conf["longitude"], 1)}
    if a.ha_error:
        out["ha_error"] = a.ha_error
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out))
    print(a.out, len(states), "states", sum(len(v) for v in inv_hist.values()), "history points")


if __name__ == "__main__":
    main()
