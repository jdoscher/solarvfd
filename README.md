# solarvfd

A white graphic-VFD style solar board for a Raspberry Pi touch display (screen switcher and
launchers live in [plantshell](https://github.com/jdoscher/plantshell) `pi/`): one Monopoly
title-deed card per Enphase microinverter plus a system card, fed from Home Assistant.

- `solarvfd/model.py` turns HA states + today's history into cards and fault flags (pure, tested).
- `solarvfd/server.py` stdlib server on 127.0.0.1:8077: polls `/api/states` every 15 s and
  today's inverter history every 5 min; serves `web/` and `/api/state`. The HA token never
  reaches the browser.
- `web/vfd.js` draws everything on a 640x360 dot grid (2 px pitch at 1280x720): 5x7 dot-matrix
  font, unlit dots faintly visible, blurred glow layer. Colour only for faults.
- Big numbers: `web/bigfont.js`, a 24-dot bitmap of Barlow Semi Condensed Bold
  (`fonts/`, SIL OFL 1.1), rebuilt with
  `uv run --with pillow --with fonttools --with brotli python tools/make_bigfont.py fonts/BarlowSemiCondensed-Bold.ttf 24 --js web/bigfont.js`
  (`--preview out.png` to compare fonts).

## Cards
System card: kW now and kWh today from the **sum of the inverters** (an Envoy production
CT can be miswired or miscalibrated, so its value is only shown as `CT KW`), live count,
% of nameplate (panels x `SOLARVFD_RATED_W`). Panel card: watts, % of `SOLARVFD_RATED_W`
(your microinverter's AC rating; HA's long-term statistics show where they clip), today's
peak + time, kWh today (step-integrated history), last report age. The grid holds 27 cards
(system + 26 panels).

Faults (card turns red): `N/A` unavailable; in daylight (sun > 3 deg) `STALE` no report
for 30 min, and once the median panel is >= 30 W, `OFF` (0 W) or `LOW` (< 25% of median).
At night cards dim and read `SLEEP`. HA unreachable = red banner over dimmed cards.
Burn-in guard: the grid moves one dot every 15 min.

## Install (on the Pi, as the desktop user)
```bash
sudo apt-get install -y chromium
./scripts/install.sh          # user service + desktop autostart; config in ~/.config/solarvfd/
```
Config `~/.config/solarvfd/solarvfd.env` (600): `HA_URL`, `HA_TOKEN` (a non-admin HA
user), `SOLARVFD_RATED_W`, `SOLARVFD_PORT`, optional `SOLARVFD_FIXTURE` (replay).
Panel names: `~/.config/solarvfd/names.json` `{"<inverter serial>": "ROOF N1"}` (10 chars max).

`scripts/kioskctl.sh on|off|restart|status|shot` controls the screen.

## Develop
`python3 -m unittest` - fault rules, energy integration, sun elevation.
`tools/make_fixture.py --at 14:10 -o fixtures/day.json [--fault SERIAL=0] [--ha-error MSG]`
captures a replayable snapshot (needs HA_URL/HA_TOKEN; fixtures are gitignored), then
`python3 -m solarvfd.server --fixture fixtures/day.json --port 8078`.
Headless shot: `chromium --headless=new --password-store=basic --window-size=1280,720
--virtual-time-budget=3000 --screenshot=out.png http://127.0.0.1:8078/`
(`--password-store=basic` or Chromium pops a keyring prompt on the desktop).

## License
Code: MIT, see `LICENSE`. `fonts/BarlowSemiCondensed-Bold.ttf` (and the bitmap in
`web/bigfont.js` made from it) is under the SIL Open Font License 1.1, see `fonts/OFL-Barlow.txt`.
