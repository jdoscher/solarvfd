// solarvfd: draws a graphic VFD (640x360 dot grid) of Monopoly-style cards.
"use strict";

const GW = 640, GH = 360;                 // dot grid
const CARD_W = 66, CARD_H = 108, COLS = 9, ROWS = 3, GAP_X = 5, GAP_Y = 9;
const POLL_MS = 5000;
const SHIFT_MIN = 15;                      // burn-in guard: move the grid by a dot every 15 min
const SEGMENTS = 20;

// colour slots in the dot buffer
const OFF = 0, LIT = 1, DIM = 2, RED = 3, RED_DIM = 4;
const COLOURS = {
  [LIT]: "#eef4ff",
  [DIM]: "rgba(238,244,255,0.42)",
  [RED]: "#ff4636",
  [RED_DIM]: "rgba(255,70,54,0.55)",
};
const GHOST = "#16181c";
const BG = "#030304";

const canvas = document.getElementById("vfd");
const ctx = canvas.getContext("2d");
const layer = document.createElement("canvas");
const lctx = layer.getContext("2d");
const buf = new Uint8Array(GW * GH);
let last = null, lastJson = "", fetchFailSince = null, ghostPattern = null, pitch = 2;

// ---------- dot primitives ----------
function set(x, y, c) {
  if (x >= 0 && y >= 0 && x < GW && y < GH) buf[y * GW + x] = c;
}
function fill(x0, y0, w, h, c) {
  for (let y = y0; y < y0 + h; y++) for (let x = x0; x < x0 + w; x++) set(x, y, c);
}
function frame(x0, y0, w, h, c) {
  for (let x = x0; x < x0 + w; x++) { set(x, y0, c); set(x, y0 + h - 1, c); }
  for (let y = y0; y < y0 + h; y++) { set(x0, y, c); set(x0 + w - 1, y, c); }
}
function dotted(x0, y, w, c) {
  for (let x = x0; x < x0 + w; x += 2) set(x, y, c);
}
function glyph(ch) { return FONT[ch] || FONT["?"]; }
function textWidth(s, scale = 1) {
  let w = 0;
  for (const ch of s) w += (glyph(ch)[0] + 1) * scale;
  return Math.max(0, w - scale);
}
function text(s, x, y, c, scale = 1) {
  for (const ch of s) {
    const g = glyph(ch), gw = g[0];
    for (let r = 0; r < 7; r++) {
      const bits = g[r + 1];
      for (let col = 0; col < gw; col++) {
        if (bits & (1 << (gw - 1 - col))) fill(x + col * scale, y + r * scale, scale, scale, c);
      }
    }
    x += (gw + 1) * scale;
  }
}
// large digits: pre-rasterised bitmap font (web/bigfont.js), drawn at the native dot pitch
const BIG_GAP = 2;
function bigWidth(s) {
  let w = 0;
  for (const ch of s) w += (BIGFONT[ch] || BIGFONT[" "])[0] + BIG_GAP;
  return Math.max(0, w - BIG_GAP);
}
function bigText(s, cx, y, c) {
  let x = Math.round(cx - bigWidth(s) / 2);
  for (const ch of s) {
    const g = BIGFONT[ch] || BIGFONT[" "];
    for (let r = 1; r < g.length; r++) {
      const line = g[r];
      for (let col = 0; col < line.length; col++) if (line.charCodeAt(col) === 49) set(x + col, y + r - 1, c);
    }
    x += g[0] + BIG_GAP;
  }
}
function textC(s, cx, y, c, scale = 1) { text(s, Math.round(cx - textWidth(s, scale) / 2), y, c, scale); }
function textR(s, rx, y, c, scale = 1) { text(s, rx - textWidth(s, scale), y, c, scale); }
// label left, value right, on one row of a card
function row(x, y, w, label, value, c) {
  text(label, x, y, c);
  textR(value, x + w, y, c);
}

// ---------- formatting ----------
const up = (s) => String(s).toUpperCase();
function fmtW(w) { return w == null ? "--" : String(Math.round(w)); }
function fmtAge(min) {
  if (min == null) return "--";
  if (min < 1) return "NOW";
  if (min < 60) return Math.floor(min) + "M";
  if (min < 48 * 60) return Math.floor(min / 60) + "H";
  return Math.floor(min / 1440) + "D";
}
function fmtTime(iso) {
  if (!iso) return "--:--";
  const d = new Date(iso);
  return String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
}
function fmtKwh(v) { return v == null ? "--" : v >= 100 ? v.toFixed(0) : v >= 10 ? v.toFixed(1) : v.toFixed(2); }
function fmtPct(p) { return p == null ? "--%" : Math.round(p * 100) + "%"; }

// ---------- cards ----------
function bar(x, y, pct, c) {
  // 20 segments, no frame; unlit segments stay as ghost dots, like a real bargraph tube
  const n = pct == null ? 0 : Math.max(pct > 0 ? 1 : 0, Math.round(pct * SEGMENTS));
  for (let i = 0; i < n; i++) fill(x + i * 3, y, 2, 5, c);
}

function card(x, y, d) {
  // No outline: the inverted title band and the bar bracket each card, white space does the rest.
  const c = d.fault ? (d.dim ? RED_DIM : RED) : (d.dim ? DIM : LIT);
  const w = CARD_W, cx = x + w / 2, inner = w - 6;
  fill(x, y, w, 19, c);                       // title band, like a deed's colour bar
  textC(d.kind, cx, y + 2, OFF);
  textC(d.name, cx, y + 10, OFF);
  bigText(d.big, cx, y + 25, c);              // 24 dots high
  row(x + 3, y + 54, inner, d.unit, d.pctText, c);
  d.rows.forEach(([l, v], i) => row(x + 3, y + 67 + i * 9, inner, l, v, c));
  bar(x + 3, y + 103, d.pct, c);
}

function panelCard(p, night, stale) {
  let status = ["SEEN", fmtAge(p.age_min)];
  if (p.fault) status = ["FAULT", p.fault.startsWith("NO ") ? "N/A" : p.fault];
  else if (night) status = ["SLEEP", fmtAge(p.age_min)];
  return {
    kind: "INVERTER", name: up(p.name).slice(0, 10), fault: !!p.fault, dim: (night && !p.fault) || stale,
    big: p.w == null ? "--" : fmtW(p.w), unit: "WATTS", pct: p.pct, pctText: fmtPct(p.pct),
    rows: [["PEAK", p.peak_w == null ? "--" : fmtW(p.peak_w) + "W"], ["AT", fmtTime(p.peak_at)],
           ["KWH", fmtKwh(p.kwh_today)], status],
  };
}

function systemCard(e, night, stale) {
  let status = ["SEEN", fmtAge(e.age_min)];
  if (e.fault) status = ["FAULT", e.fault.startsWith("NO ") ? "N/A" : e.fault];
  else if (night) status = ["SLEEP", fmtAge(e.age_min)];
  const kw = e.kw == null ? "--" : e.kw.toFixed(2);
  return {
    kind: "SYSTEM", name: "ENVOY", fault: !!e.fault, dim: (night && !e.fault) || stale,
    big: kw, unit: "KW", pct: e.pct, pctText: fmtPct(e.pct),
    rows: [["KWH", fmtKwh(e.kwh_today)], ["LIVE", `${e.live ?? "-"}/${e.total ?? "-"}`],
           ["CT KW", e.ct_kw == null ? "--" : e.ct_kw.toFixed(2)], status],
  };
}

function banner(lines) {
  const w = Math.max(...lines.map((s) => textWidth(s))) + 16, h = lines.length * 10 + 10;
  const x = Math.round((GW - w) / 2), y = Math.round((GH - h) / 2);
  fill(x - 2, y - 2, w + 4, h + 4, OFF);
  frame(x, y, w, h, RED);
  frame(x + 2, y + 2, w - 4, h - 4, RED);
  lines.forEach((s, i) => textC(s, x + w / 2, y + 6 + i * 10, RED));
}

// ---------- compose ----------
function compose(s) {
  buf.fill(OFF);
  const slot = Math.floor(Date.now() / (SHIFT_MIN * 60000)) % 4;
  const [sx, sy] = [[0, 0], [1, 0], [1, 1], [0, 1]][slot];
  const ox = Math.floor((GW - (COLS * CARD_W + (COLS - 1) * GAP_X)) / 2) - 1 + sx;
  const oy = Math.floor((GH - (ROWS * CARD_H + (ROWS - 1) * GAP_Y)) / 2) - 1 + sy;
  const haDown = !s || (s.ha && !s.ha.ok);
  const serverDown = fetchFailSince && Date.now() - fetchFailSince > 20000;
  const stale = haDown || serverDown;
  const night = s && s.sun_up === false;
  const cards = [];
  if (s && s.envoy) cards.push(systemCard(s.envoy, night, stale));
  for (const p of (s && s.panels) || []) cards.push(panelCard(p, night, stale));
  cards.slice(0, COLS * ROWS).forEach((d, i) => {
    card(ox + (i % COLS) * (CARD_W + GAP_X), oy + Math.floor(i / COLS) * (CARD_H + GAP_Y), d);
  });
  if (serverDown) banner(["DISPLAY SERVER NOT RESPONDING", "SINCE " + fmtTime(new Date(fetchFailSince).toISOString())]);
  else if (s && s.ha && !s.ha.ok) {
    const lines = ["HOME ASSISTANT OFFLINE", up(s.ha.error || "").replace(/[^A-Z0-9 .:/#%()+-]/g, "").slice(0, 34)];
    if (s.ha.ok_at) lines.push("LAST DATA " + fmtTime(s.ha.ok_at));
    banner(lines);
  }
}

// ---------- paint ----------
function resize() {
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.round(window.innerWidth * dpr);
  canvas.height = Math.round(window.innerHeight * dpr);
  layer.width = canvas.width; layer.height = canvas.height;
  pitch = Math.min(canvas.width / GW, canvas.height / GH);
  const tile = document.createElement("canvas");
  tile.width = tile.height = Math.max(1, Math.round(pitch));
  const t = tile.getContext("2d");
  t.fillStyle = GHOST;
  t.fillRect(0, 0, dotSize(), dotSize());
  ghostPattern = ctx.createPattern(tile, "repeat");
}
function dotSize() { return Math.max(1, pitch * 0.78); }

function paint() {
  const W = canvas.width, H = canvas.height, ds = dotSize();
  const offX = (W - GW * pitch) / 2, offY = (H - GH * pitch) / 2;
  lctx.clearRect(0, 0, W, H);
  for (const c of [LIT, DIM, RED, RED_DIM]) {
    lctx.fillStyle = COLOURS[c];
    lctx.beginPath();
    for (let y = 0; y < GH; y++) {
      const base = y * GW;
      for (let x = 0; x < GW; x++) if (buf[base + x] === c) lctx.rect(offX + x * pitch, offY + y * pitch, ds, ds);
    }
    lctx.fill();
  }
  ctx.fillStyle = BG;
  ctx.fillRect(0, 0, W, H);
  ctx.save();
  ctx.translate(offX, offY);
  ctx.fillStyle = ghostPattern;
  ctx.fillRect(0, 0, GW * pitch, GH * pitch);
  ctx.restore();
  // phosphor glow: blurred copy under the sharp dots
  ctx.save();
  ctx.filter = `blur(${(pitch * 1.4).toFixed(1)}px)`;
  ctx.globalAlpha = 0.75;
  ctx.drawImage(layer, 0, 0);
  ctx.restore();
  ctx.drawImage(layer, 0, 0);
}

function render() { compose(last); paint(); document.body.dataset.ready = "1"; }

async function poll() {
  try {
    const r = await fetch("/api/state" + location.search, { cache: "no-store" });
    if (!r.ok) throw new Error(r.status);
    const j = await r.text();
    fetchFailSince = null;
    if (j !== lastJson) { lastJson = j; last = JSON.parse(j); render(); }
  } catch (e) {
    fetchFailSince = fetchFailSince || Date.now();
    render();
  }
}

// hold 2 s anywhere = back to the desktop (handled by a local listener on the Pi, if present)
let holdTimer = null;
addEventListener("pointerdown", () => {
  holdTimer = setTimeout(() => {
    fetch("http://127.0.0.1:8079/exit", { method: "POST", mode: "no-cors" }).catch(() => {});
  }, 2000);
});
for (const ev of ["pointerup", "pointercancel"]) addEventListener(ev, () => clearTimeout(holdTimer));
addEventListener("contextmenu", (e) => e.preventDefault());

window.addEventListener("resize", () => { resize(); render(); });
resize();
render();
poll();
setInterval(poll, POLL_MS);
setInterval(render, 60000);  // ages and the burn-in shift move even when data doesn't
