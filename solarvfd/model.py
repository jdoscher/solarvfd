"""Turn Home Assistant states + today's history into the card model the page draws.

Pure functions only (no I/O) so the fault rules are unit-testable.
"""
from __future__ import annotations

import statistics
from datetime import datetime, timedelta, timezone

INVERTER_PREFIX = "sensor.inverter_"
STALE_MIN = 30          # a panel that hasn't reported in this long (in daylight) is a fault
LOW_FRACTION = 0.25     # below this share of the median panel (in daylight) is a fault
MIN_MEDIAN_W = 30       # don't judge LOW/OFF when the whole array is barely producing
SUN_UP_ELEV = 3.0       # degrees; below this the array is asleep


def _num(state):
    try:
        return float(state)
    except (TypeError, ValueError):
        return None


def _ts(s):
    return datetime.fromisoformat(s) if s else None


def find_envoy(states: dict) -> str | None:
    for eid in states:
        if eid.startswith("sensor.envoy_") and eid.endswith("_current_power_production"):
            return eid[: -len("_current_power_production")]
    return None


def history_stats(series: list[dict], now: datetime) -> dict:
    """Peak W, its time, and kWh today from a minimal_response history series."""
    pts = []
    for p in series:
        v = _num(p.get("state"))
        t = _ts(p.get("last_changed"))
        if v is not None and t is not None:
            pts.append((t, v))
    if not pts:
        return {"peak_w": None, "peak_at": None, "kwh_today": None}
    peak_t, peak_v = max(pts, key=lambda tv: tv[1])
    # Enphase reports a 5-min average; HA keeps the value until the next change, so
    # integrate as a step function, capping each step at 20 min to ignore overnight gaps.
    wh = 0.0
    for (t0, v0), (t1, _) in zip(pts, pts[1:] + [(now, None)]):
        dt = min((t1 - t0).total_seconds(), 1200)
        if dt > 0:
            wh += v0 * dt / 3600
    return {
        "peak_w": peak_v,
        "peak_at": peak_t.isoformat() if peak_v > 0 else None,
        "kwh_today": wh / 1000,
    }


def sun_elevation(lat: float, lon: float, when: datetime) -> float:
    """Solar elevation in degrees (NOAA approximation, good to ~0.5 deg)."""
    import math
    t = when.astimezone(timezone.utc)
    doy = t.timetuple().tm_yday
    hour = t.hour + t.minute / 60 + t.second / 3600
    g = 2 * math.pi / 365 * (doy - 1 + (hour - 12) / 24)
    decl = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g)
            + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    eqt = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g)
                    - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    tst = hour * 60 + eqt + 4 * lon
    ha = math.radians(tst / 4 - 180)
    la = math.radians(lat)
    cosz = math.sin(la) * math.sin(decl) + math.cos(la) * math.cos(decl) * math.cos(ha)
    return 90 - math.degrees(math.acos(max(-1.0, min(1.0, cosz))))


def build(states_list: list[dict], hist: dict, now: datetime, cfg: dict) -> dict:
    """states_list: /api/states; hist: entity_id -> history series for today."""
    states = {s["entity_id"]: s for s in states_list}
    rated = float(cfg.get("rated_w", 300))
    names = cfg.get("names", {})
    sun = states.get("sun.sun")
    elev = _num(sun["attributes"].get("elevation")) if sun else None
    if elev is None and cfg.get("lat") is not None:
        elev = sun_elevation(cfg["lat"], cfg["lon"], now)
    sun_up = elev is not None and elev > SUN_UP_ELEV

    panels = []
    for eid in sorted(e for e in states if e.startswith(INVERTER_PREFIX) and e[len(INVERTER_PREFIX):].isdigit()):
        s = states[eid]
        serial = eid[len(INVERTER_PREFIX):]
        w = _num(s["state"])
        rep = _ts(s.get("last_reported") or s.get("last_updated"))
        p = {
            "id": eid,
            "serial": serial,
            "name": names.get(serial) or "#" + serial[-4:],
            "w": w,
            "pct": None if w is None else max(0.0, min(1.0, w / rated)),
            "reported_at": rep.isoformat() if rep else None,
            "age_min": None if rep is None else (now - rep).total_seconds() / 60,
            "fault": None,
        }
        p.update(history_stats(hist.get(eid, []), now))
        panels.append(p)

    live = [p["w"] for p in panels if p["w"] is not None and p["age_min"] is not None and p["age_min"] < STALE_MIN]
    median = statistics.median(live) if live else 0.0
    judging = sun_up and median >= MIN_MEDIAN_W
    for p in panels:
        if p["w"] is None:
            p["fault"] = "NO DATA"
        elif sun_up and live and p["age_min"] is not None and p["age_min"] >= STALE_MIN:
            p["fault"] = "STALE"
        elif judging and p["w"] <= 0:
            p["fault"] = "OFF"
        elif judging and p["w"] < median * LOW_FRACTION:
            p["fault"] = "LOW"

    env = find_envoy(states)
    fresh = [p for p in panels if p["w"] is not None and p["age_min"] is not None and p["age_min"] < STALE_MIN]
    cap_w = rated * len(panels)
    sum_w = sum(p["w"] for p in fresh)
    # System numbers come from the inverter sum. An Envoy production CT can be miswired or
    # miscalibrated, so its reading is only shown as a side line for comparison.
    envoy = {
        "present": env is not None, "fault": None,
        "kw": sum_w / 1000 if panels else None,
        "kwh_today": sum(p["kwh_today"] or 0 for p in panels) if panels else None,
        "peak_w_max": max((p["peak_w"] or 0 for p in panels), default=0),
        "pct": max(0.0, min(1.0, sum_w / cap_w)) if cap_w else None,
        "cap_kw": cap_w / 1000,
    }
    if env:
        st = states.get(f"{env}_current_power_production")
        rep = _ts(st.get("last_reported")) if st else None
        envoy.update({
            "serial": env.split("_")[-1],
            "ct_kw": _num(st["state"]) if st else None,
            "age_min": None if rep is None else (now - rep).total_seconds() / 60,
        })
        if envoy["ct_kw"] is None:
            envoy["fault"] = "NO DATA"
        elif sun_up and envoy["age_min"] is not None and envoy["age_min"] >= STALE_MIN:
            envoy["fault"] = "STALE"
    else:
        envoy["fault"] = "NO ENVOY"

    nfault = sum(1 for p in panels if p["fault"])
    envoy["live"] = len(panels) - nfault
    envoy["total"] = len(panels)
    return {
        "now": now.isoformat(),
        "sun_up": sun_up,
        "sun_elev": elev,
        "rated_w": rated,
        "median_w": median,
        "envoy": envoy,
        "panels": panels,
    }


def midnight(now: datetime) -> datetime:
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def since_midnight(now: datetime) -> tuple[datetime, datetime]:
    return midnight(now), now + timedelta(seconds=1)
