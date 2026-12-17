"""Dashboard สแกนหุ้นไทย (เปิดในเบราว์เซอร์ที่ http://localhost:8777)

- สแกนอัตโนมัติทุกวันทำการ 2 รอบ:
    ปิดภาคเช้า  12:45 น. (ตลาดพัก 12:30 + เผื่อข้อมูล Yahoo ล่าช้า ~15 นาที)
    ปิดตลาด     17:15 น.
- กดปุ่ม "สแกนตอนนี้" ได้ทุกเมื่อ
- ผลแต่ละรอบเก็บไว้ในโฟลเดอร์ snapshots/ ย้อนดูได้

รัน:  .venv/bin/python dashboard.py         (ต้องเปิดค้างไว้ และเครื่องไม่หลับ จึงจะสแกนอัตโนมัติได้)
"""
from __future__ import annotations

import datetime as dt
import json
import math
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

import scans
from universe import UNIVERSES, get_universe

BASE = Path(__file__).parent
SNAP_DIR = BASE / "snapshots"
PAGE = BASE / "dashboard.html"
TZ = ZoneInfo("Asia/Bangkok")
PORT = int(__import__("os").environ.get("PORT", 8777))
UNIVERSE = "ALL"  # หุ้นทั้งตลาด SET + mai; ผลจะแยกกล่อง SET100 ให้อีกชุด
SET100 = set(UNIVERSES["SET100"])

# รอบสแกนอัตโนมัติ: (รหัส, ชื่อ, เวลาเริ่ม, เวลาสุดท้ายที่ยังสแกนรอบนี้ได้)
SCHEDULE = [
    ("morning", "ปิดภาคเช้า", dt.time(12, 45), dt.time(14, 25)),  # ก่อนภาคบ่ายเปิด 14:30
    ("close", "ปิดตลาด", dt.time(17, 15), dt.time(23, 59)),
]
SESSION_TH = {"morning": "ปิดภาคเช้า", "close": "ปิดตลาด", "manual": "สแกนล่าสุด"}

state = {"running": False, "session": None, "started": None, "error": None, "last_id": None}
lock = threading.Lock()


def now() -> dt.datetime:
    return dt.datetime.now(TZ)


def market_phase(t: dt.datetime) -> str:
    if t.weekday() >= 5:
        return "วันหยุด"
    hm = t.hour * 60 + t.minute
    for start, end, name in [(0, 600, "ก่อนเปิดตลาด"), (600, 750, "ภาคเช้า"), (750, 870, "พักเที่ยง"),
                             (870, 1000, "ภาคบ่าย")]:
        if start <= hm < end:
            return name
    return "ปิดตลาดแล้ว"


# ---------------------------------------------------------------- แปลงผลเป็น JSON
def num(v, d=4):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) or math.isinf(v) else round(v, d)


def ser_checks(checks):
    return [{"name": n, "value": str(v), "ok": bool(p)} for n, v, p in checks]


def ser_info(info):
    out = {}
    for k, v in info.items():
        out[k] = v.isoformat() if isinstance(v, dt.date) else (v if isinstance(v, str) or v is None else num(v))
    return out


def ser_breakout(sym, x, liq):
    s = x["series"]
    n = 130
    close, ma = s["close"].iloc[-n:], s["sma"].iloc[-n:]
    off = len(s["close"]) - len(close)
    return {"symbol": sym, "set100": sym in SET100, "turnover_mb": num(liq, 1), "info": ser_info(x["info"]),
            "checks": ser_checks(x["checks"]),
            "chart": {"dates": [d.strftime("%Y-%m-%d") for d in close.index], "close": [num(v) for v in close],
                      "ma": [num(v) for v in ma],
                      "mark": (s["break_idx"] - off) if s["break_idx"] is not None and s["break_idx"] >= off else None}}


def ser_macd(sym, x, liq):
    s = x["series"]
    n = 130
    close = s["close"].iloc[-n:]
    off = len(s["close"]) - len(close)
    ci = s["cross_idx"]
    return {"symbol": sym, "set100": sym in SET100, "turnover_mb": num(liq, 1), "info": ser_info(x["info"]),
            "checks": ser_checks(x["checks"]),
            "chart": {"dates": [d.strftime("%Y-%m-%d") for d in close.index], "close": [num(v) for v in close],
                      "line": [num(v, 5) for v in s["line"].iloc[-n:]], "signal": [num(v, 5) for v in s["signal"].iloc[-n:]],
                      "hist": [num(v, 5) for v in s["hist"].iloc[-n:]],
                      "mark": (ci - off) if ci is not None and ci >= off else None}}


def ser_range(sym, x, liq):
    s = x["series"]
    n = 60
    close = s["close"].iloc[-n:]
    off = len(s["close"]) - len(close)
    return {"symbol": sym, "set100": sym in SET100, "turnover_mb": num(liq, 1), "info": ser_info(x["info"]),
            "checks": ser_checks(x["checks"]),
            "chart": {"dates": [d.strftime("%Y-%m-%d") for d in close.index], "close": [num(v) for v in close],
                      "high": [num(v) for v in s["high"].iloc[-n:]], "low": [num(v) for v in s["low"].iloc[-n:]],
                      "ma": [num(v) for v in s["ema"].iloc[-n:]],
                      "box_start": s["box_start"] - off, "box_high": num(s["box_high"]), "box_low": num(s["box_low"]),
                      "mark": len(close) - 1}}


def ser_reversal(sym, x, liq):
    s = x["series"]
    close, ma = s["close"].iloc[-60:], s["sma"].iloc[-60:]
    out = {"symbol": sym, "set100": sym in SET100, "turnover_mb": num(liq, 1), "info": ser_info(x["info"]), "checks": ser_checks(x["checks"]),
           "chart": {"dates": [d.strftime("%Y-%m-%d") for d in close.index], "close": [num(v) for v in close],
                     "ma": [num(v) for v in ma], "mark": len(close) - 1}}
    div = x.get("div") or {}
    if div.get("pass"):
        h, r = div["h"], div["rsi"]
        start = max(0, min(div["p1"] - 10, len(h) - 90))
        hh = h.iloc[start:]
        out["hourly"] = {"times": [t.strftime("%d/%m %H:%M") for t in hh.index],
                         "close": [num(v) for v in hh["Close"]], "low": [num(v) for v in hh["Low"]],
                         "high": [num(v) for v in hh["High"]], "rsi": [num(v, 2) for v in r.iloc[start:]],
                         "p1": div["p1"] - start, "p2": div["p2"] - start}
    return out


RSI_NEAR = 5  # หุ้นที่ขาดแค่ RSI: ต้องห่างเกณฑ์ไม่เกิน 5 จุด จึงนับว่า "เกือบผ่าน"
NEAR_KEYS = ("breakout", "macd_zero", "macd_signal", "range_break", "reversal")


def near_misses(res, cfg):
    """หุ้นที่ขาดอีก 1 เงื่อนไข และค่าที่ขาดอยู่ใกล้เกณฑ์ (ใกล้เบรค/ใกล้ตัด/RSI ห่างไม่เกิน 5 จุด)"""
    out = {k: [] for k in NEAR_KEYS}
    for sym, a in res["all"].items():
        if not a["liq_ok"]:
            continue
        for key in NEAR_KEYS:
            r = a.get(key)
            if not r:
                continue
            failed = [c for c in r["checks"] if not c[2]]
            total = len(r["checks"])
            if len(failed) != 1 or (key == "reversal" and total != 5):
                continue
            main_failed = failed[0] is r["checks"][0]
            if key == "breakout" and main_failed:
                # ยังอยู่ใต้เส้นแต่ห่างไม่เกิน 2% (หุ้นที่ยืนเหนือเส้นมานานแล้ว ไม่ใช่ "เพิ่งเริ่ม" จึงไม่นับ)
                gap = r["info"]["pct_above_ma"]
                if r["info"]["days_since_break"] or gap < -2:
                    continue
                failed = [("ยังไม่เบรค " + r["info"]["ma_label"] + " (ใกล้เส้น)", f"ห่างเส้น {gap:+.1f}%", False)]
            elif key in ("macd_zero", "macd_signal") and main_failed:
                # ยังติดลบ แต่ถ้าแรงส่งเท่าวันนี้ จะตัดขึ้นในวันทำการถัดไป (ค่าวันนี้ + ส่วนเพิ่มวันนี้ ≥ 0)
                v, pv = r["now"], r["prev"]
                if r["info"]["days_since_cross"] or not (v < 0 and v > pv and v + (v - pv) >= 0):
                    continue
                what = "เส้น MACD" if key == "macd_zero" else "Histogram"
                failed = [(f"{what} ยังติดลบ แต่ใกล้ตัดขึ้น (แรงส่งเท่าวันนี้จะตัดในวันถัดไป)",
                           f"{v:+.3f} (วันก่อน {pv:+.3f})", False)]
            elif key == "range_break" and main_failed:
                gap = r["info"]["pct_above_box"]
                if gap < -2:
                    continue
                failed = [("ยังไม่เบรคกรอบบน 10 วัน (ใกล้กรอบ)",
                           f"ปิด {r['info']['close']:.2f} / กรอบบน {r['info']['box_high']:.2f} ({gap:+.1f}%)", False)]
            elif failed[0][0].startswith("RSI"):
                # ขาดแค่ RSI: นับเฉพาะที่ห่างเกณฑ์ไม่เกิน RSI_NEAR จุด
                rv_ = r["info"]["rsi"]
                lim = {"breakout": cfg["breakout"]["rsi_min"], "macd_zero": cfg["macd"]["rsi_min"],
                       "macd_signal": cfg["macd"]["rsi_min"], "range_break": cfg["range_break"]["rsi_min"],
                       "reversal": cfg["reversal"]["rsi_max"]}[key]
                if abs(rv_ - lim) > RSI_NEAR:
                    continue
            out[key].append({"symbol": sym, "set100": sym in SET100, "close": num(r["info"]["close"]),
                             "rsi": num(r["info"]["rsi"], 1),
                             "failed": failed[0][0], "value": str(failed[0][1]),
                             "passed": total - 1, "total": total, "turnover_mb": num(a["turnover_mb"], 0)})
    for v in out.values():
        v.sort(key=lambda x: x["symbol"])
    return out


def do_scan(session: str, asof: dt.date | None = None):
    """รันสแกนแล้วบันทึกเป็น snapshots/YYYY-MM-DD_<session>.json"""
    with lock:
        if state["running"]:
            return
        state.update(running=True, session=session, started=now().isoformat(), error=None)
    try:
        t0 = now()
        cfg = scans.CONFIG
        symbols = get_universe(UNIVERSE)
        res = scans.run(symbols, ["breakout", "macd_zero", "macd_signal", "range_break", "reversal"], asof, refresh=asof is None, cfg=cfg, near_miss=True)
        today = asof or t0.date()
        payload = {
            "id": f"{today}_{session}", "date": today.isoformat(), "session": session,
            "session_th": SESSION_TH[session], "scanned_at": t0.strftime("%Y-%m-%d %H:%M"),
            "phase_at_scan": "ย้อนหลัง" if asof else market_phase(t0), "scan_date": res["scan_date"].isoformat(),
            "no_trading": res["scan_date"] != today, "universe": UNIVERSE, "n_symbols": len(res["all"]),
            "config": {"min_turnover": cfg["min_turnover"], "breakout": cfg["breakout"], "reversal": cfg["reversal"],
                       "macd": cfg["macd"], "range_break": cfg["range_break"]},
            "breakout": [ser_breakout(x["symbol"], x, x["turnover_mb"]) for x in res["breakout"]],
            "range_break": [ser_range(x["symbol"], x, x["turnover_mb"]) for x in res["range_break"]],
            "reversal": [ser_reversal(x["symbol"], x, x["turnover_mb"]) for x in res["reversal"]],
            "macd_zero": [ser_macd(x["symbol"], x, x["turnover_mb"]) for x in res["macd_zero"]],
            "macd_signal": [ser_macd(x["symbol"], x, x["turnover_mb"]) for x in res["macd_signal"]],
            "near": near_misses(res, cfg),
            "elapsed_s": round((now() - t0).total_seconds()),
        }
        SNAP_DIR.mkdir(exist_ok=True)
        (SNAP_DIR / f"{payload['id']}.json").write_text(json.dumps(payload, ensure_ascii=False))
        state["last_id"] = payload["id"]
        print(f"[{now():%H:%M}] สแกน {SESSION_TH[session]} เสร็จ: ระบบ1 {len(payload['breakout'])} · "
              f"ระบบ2 {len(payload['macd_zero'])} · ระบบ3 {len(payload['macd_signal'])} · "
              f"ระบบ4 {len(payload['range_break'])} · ระบบ5 {len(payload['reversal'])} ({payload['elapsed_s']} วิ)")
    except Exception as e:
        traceback.print_exc()
        state["error"] = f"{type(e).__name__}: {e}"
    finally:
        state["running"] = False


def scheduler():
    last_try = {}
    while True:
        t = now()
        if t.weekday() < 5:
            for key, _, start, end in SCHEDULE:
                f = SNAP_DIR / f"{t.date()}_{key}.json"
                tried = last_try.get(key)
                if (start <= t.time() <= end and not f.exists() and not state["running"]
                        and (tried is None or (t - tried).total_seconds() > 600)):  # ล้มเหลว -> ลองใหม่ทุก 10 นาที
                    last_try[key] = t
                    do_scan(key)
        time.sleep(30)


def next_auto(t: dt.datetime):
    for i in range(8):
        d = t.date() + dt.timedelta(days=i)
        if d.weekday() >= 5:
            continue
        for key, name, start, end in SCHEDULE:
            at = dt.datetime.combine(d, start, TZ)
            if (SNAP_DIR / f"{d}_{key}.json").exists():
                continue
            if at > t or (i == 0 and start <= t.time() <= end):
                return {"session": key, "name": name, "at": at.strftime("%Y-%m-%d %H:%M")}
    return None


def list_snapshots():
    items = []
    files = sorted(SNAP_DIR.glob("*.json"), key=lambda f: (f.stem[:10], f.stat().st_mtime), reverse=True)
    for f in files:  # วันที่ล่าสุดก่อน ภายในวันเดียวกันเรียงตามเวลาที่สแกน
        date, session = f.stem.split("_", 1)
        items.append({"id": f.stem, "date": date, "session": session, "session_th": SESSION_TH.get(session, session)})
    return items


# ---------------------------------------------------------------- เว็บเซิร์ฟเวอร์
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, body, ctype="application/json; charset=utf-8", code=200):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path in ("/", "/index.html"):
            return self._send(PAGE.read_bytes(), "text/html; charset=utf-8")
        if u.path == "/api/status":
            t = now()
            snaps = list_snapshots()
            return self._send({"now": t.strftime("%Y-%m-%d %H:%M:%S"), "phase": market_phase(t),
                               "running": state["running"], "running_session": state["session"],
                               "started": state["started"], "error": state["error"],
                               "latest": snaps[0]["id"] if snaps else None, "next": next_auto(t),
                               "schedule": [{"session": k, "name": n, "at": s.strftime("%H:%M")} for k, n, s, _ in SCHEDULE]})
        if u.path == "/api/snapshots":
            return self._send(list_snapshots())
        if u.path == "/api/snapshot":
            sid = parse_qs(u.query).get("id", [""])[0]
            f = SNAP_DIR / f"{Path(sid).name}.json"
            if not f.exists():
                return self._send({"error": "not found"}, code=404)
            return self._send(f.read_bytes())
        self._send({"error": "not found"}, code=404)

    def do_POST(self):
        if urlparse(self.path).path == "/api/scan":
            if state["running"]:
                return self._send({"ok": False, "msg": "กำลังสแกนอยู่"})
            threading.Thread(target=do_scan, args=("manual",), daemon=True).start()
            return self._send({"ok": True})
        self._send({"error": "not found"}, code=404)


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--backfill", nargs="+", metavar="YYYY-MM-DD", help="สร้างผลรอบปิดตลาดของวันที่ผ่านมาแล้วออก")
    a = ap.parse_args()
    SNAP_DIR.mkdir(exist_ok=True)
    if a.backfill:
        for d in a.backfill:
            do_scan("close", dt.date.fromisoformat(d))
        return
    threading.Thread(target=scheduler, daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    url = f"http://localhost:{PORT}"
    print(f"Dashboard: {url}  (กด Ctrl+C เพื่อปิด)")
    print("สแกนอัตโนมัติ: " + ", ".join(f"{n} {s:%H:%M}" for _, n, s, _ in SCHEDULE) + " (จันทร์–ศุกร์)")
    if not list_snapshots():
        threading.Thread(target=do_scan, args=("manual",), daemon=True).start()
    import os
    if not os.environ.get("NO_BROWSER"):
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
