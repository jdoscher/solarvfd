import unittest
from datetime import datetime, timedelta, timezone

from solarvfd import model

NOW = datetime(2026, 6, 21, 19, 0, tzinfo=timezone.utc)  # noon PDT


def inv(serial, w, age_min=2):
    t = (NOW - timedelta(minutes=age_min)).isoformat()
    return {"entity_id": f"sensor.inverter_{serial}", "state": str(w), "attributes": {},
            "last_changed": t, "last_updated": t, "last_reported": t}


def sun(elev):
    return {"entity_id": "sun.sun", "state": "above_horizon" if elev > 0 else "below_horizon",
            "attributes": {"elevation": elev}}


def envoy(kw, age_min=1):
    t = (NOW - timedelta(minutes=age_min)).isoformat()
    return {"entity_id": "sensor.envoy_123_current_power_production", "state": str(kw), "attributes": {},
            "last_changed": t, "last_updated": t, "last_reported": t}


def faults(states):
    out = model.build(states, {}, NOW, {"rated_w": 366})
    return {p["serial"]: p["fault"] for p in out["panels"]}, out


class FaultRules(unittest.TestCase):
    def test_healthy_day(self):
        f, out = faults([sun(60), envoy(1.0)] + [inv(i, 300) for i in range(1, 6)])
        self.assertEqual(set(f.values()), {None})
        self.assertAlmostEqual(out["envoy"]["kw"], 1.5)
        self.assertAlmostEqual(out["panels"][0]["pct"], 300 / 366)

    def test_off_low_unavailable_stale(self):
        states = [sun(60), envoy(1.0), inv(1, 300), inv(2, 300), inv(3, 0), inv(4, 40),
                  inv(5, "unavailable"), inv(6, 290, age_min=45)]
        f, out = faults(states)
        self.assertEqual(f, {"1": None, "2": None, "3": "OFF", "4": "LOW", "5": "NO DATA", "6": "STALE"})
        self.assertEqual(out["envoy"]["live"], 2)

    def test_night_is_not_a_fault(self):
        f, out = faults([sun(-20), envoy(0, age_min=300)] + [inv(i, 0, age_min=300) for i in range(1, 6)])
        self.assertEqual(set(f.values()), {None})
        self.assertIsNone(out["envoy"]["fault"])
        self.assertFalse(out["sun_up"])

    def test_dim_morning_does_not_judge_low(self):
        f, _ = faults([sun(5), envoy(0.05), inv(1, 10), inv(2, 2), inv(3, 0)])
        self.assertEqual(set(f.values()), {None})

    def test_unavailable_at_night_still_faults(self):
        f, _ = faults([sun(-20), envoy(0), inv(1, 0), inv(2, "unavailable")])
        self.assertEqual(f["2"], "NO DATA")

    def test_pct_clamped(self):
        _, out = faults([sun(60), envoy(1), inv(1, 400)])
        self.assertEqual(out["panels"][0]["pct"], 1.0)

    def test_names(self):
        out = model.build([sun(60), inv(100000001234, 100)], {}, NOW, {"names": {"100000001234": "ROOF N1"}})
        self.assertEqual(out["panels"][0]["name"], "ROOF N1")
        out = model.build([sun(60), inv(100000001234, 100)], {}, NOW, {})
        self.assertEqual(out["panels"][0]["name"], "#1234")


class History(unittest.TestCase):
    def test_peak_and_energy(self):
        t0 = NOW - timedelta(hours=2)
        series = [{"state": "100", "last_changed": t0.isoformat()},
                  {"state": "300", "last_changed": (t0 + timedelta(minutes=60)).isoformat()},
                  {"state": "unavailable", "last_changed": (t0 + timedelta(minutes=70)).isoformat()}]
        h = model.history_stats(series, t0 + timedelta(minutes=70))
        self.assertEqual(h["peak_w"], 300)
        # 100 W for 20 min (gap capped) + 300 W for 10 min = 33.3 + 50 Wh
        self.assertAlmostEqual(h["kwh_today"], 0.0833, places=3)

    def test_sun_elevation(self):
        # Los Angeles, June solstice: 74 deg at 12:00 PDT, 79.4 at solar noon (~12:53 PDT)
        self.assertAlmostEqual(model.sun_elevation(34.05, -118.25, NOW), 74.0, delta=1.0)
        self.assertAlmostEqual(model.sun_elevation(34.05, -118.25, NOW + timedelta(minutes=53)), 79.4, delta=1.0)
        self.assertLess(model.sun_elevation(34.05, -118.25, NOW + timedelta(hours=12)), -20)


if __name__ == "__main__":
    unittest.main()
