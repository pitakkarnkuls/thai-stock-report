"""รายงานประจำวันหลังปิดตลาด

1. สแกนรอบปิดตลาดของวันนี้ (ถ้า dashboard สแกนไว้แล้วตอน 17:15 จะใช้ผลนั้น)
2. สร้างหน้าเว็บรายงานแบบไม่ต้องมีเซิร์ฟเวอร์ ไว้ในโฟลเดอร์ site/
   - site/index.html          หน้า dashboard (ข้อมูลโหลดจากไฟล์ข้างเคียง)
   - site/data/list.json      รายการผลสแกนที่มีในรายงาน
   - site/data/<id>.json      ผลสแกนแต่ละรอบ (เก็บย้อนหลัง KEEP รอบ)
3. พิมพ์สรุปเป็น JSON บรรทัดสุดท้าย (ให้งานอัตโนมัติอ่านต่อ)

รัน:  .venv/bin/python daily_report.py            สแกน (ถ้ายังไม่มี) + สร้างรายงาน
      .venv/bin/python daily_report.py --no-scan  สร้างรายงานจากผลที่มีอยู่
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys

import dashboard as db

SITE = db.BASE / "site"
KEEP = 15  # จำนวนรอบสแกนย้อนหลังที่ใส่ในรายงาน
MIN_SYMBOLS = 400  # สแกนได้น้อยกว่านี้ = ข้อมูลไม่ครบ ต้องสแกนใหม่ (ปกติได้ ~850-900 ตัว)

# ใส่ก่อนสคริปต์หลักของหน้า: แปลงการเรียก /api/... ให้อ่านจากไฟล์ใน data/ แทน
SHIM = """<script>
(() => {
  const real = window.fetch.bind(window);
  const json = (o, status = 200) => new Response(JSON.stringify(o), {status, headers: {"Content-Type": "application/json"}});
  let list = null;
  const getList = async () => list || (list = await (await real("data/list.json")).json());
  window.fetch = async (url, opt) => {
    const u = new URL(url, location.href);
    if (u.pathname.endsWith("/api/snapshots")) return json((await getList()).items);
    if (u.pathname.endsWith("/api/snapshot")) {
      const id = u.searchParams.get("id");
      const l = await getList();
      if (!l.items.some(s => s.id === id)) return json({error: "not found"}, 404);
      return real(`data/${id}.json`);
    }
    if (u.pathname.endsWith("/api/status")) {
      const l = await getList();
      return json({now: l.generated, phase: "รายงานประจำวัน", running: false, error: null,
                   latest: l.items.length ? l.items[0].id : null, next: null, static: true, generated: l.generated});
    }
    if (u.pathname.endsWith("/api/scan")) return json({ok: false});
    return real(url, opt);
  };
})();
</script>
<style>#scanBtn{display:none}</style>
"""
SEARCH = ('<meta name="claude:search" content="รายงานสแกนหุ้นไทยประจำวันหลังปิดตลาด แสดงหุ้นที่ผ่านเงื่อนไข 5 ระบบ '
          'พร้อมตารางสรุปและกราฟของแต่ละตัว เลือกดูผลย้อนหลังตามวันที่ได้ หน้าตาเป็น dashboard พื้นขาว '
          'แยกสีตามระบบ คล้ายหน้าจอสแกนหุ้นหรือ stock screener">')


def build_site(keep: int = KEEP) -> dict:
    # วันล่าสุดก่อน ภายในวันเดียวกันให้รอบปิดตลาดขึ้นก่อน (หน้ารายงานเปิดมาที่รอบปิดตลาดล่าสุด)
    order = {"close": 0, "manual": 1, "morning": 2}
    snaps = sorted(db.list_snapshots(), key=lambda s: (s["date"], -order.get(s["session"], 3)), reverse=True)[:keep]
    if SITE.exists():
        shutil.rmtree(SITE)
    (SITE / "data").mkdir(parents=True)
    for s in snaps:
        shutil.copy(db.SNAP_DIR / f"{s['id']}.json", SITE / "data" / f"{s['id']}.json")
    now = db.now()
    (SITE / "data" / "list.json").write_text(json.dumps(
        {"generated": now.strftime("%Y-%m-%d %H:%M:%S"), "items": snaps}, ensure_ascii=False))
    page = db.PAGE.read_text(encoding="utf-8")
    page = page.replace("<title>Thai Stock Scanner</title>", "<title>รายงานสแกนหุ้นไทย</title>\n" + SEARCH, 1)
    i = page.index("<script>")
    page = page[:i] + SHIM + page[i:]
    (SITE / "index.html").write_text(page, encoding="utf-8")
    return {"snapshots": [s["id"] for s in snaps]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-scan", action="store_true")
    ap.add_argument("--force", action="store_true", help="สแกนใหม่แม้มีผลของวันนี้แล้ว")
    a = ap.parse_args()
    today = db.now().date()
    sid = f"{today}_close"
    f = db.SNAP_DIR / f"{sid}.json"
    status = "ok"
    if today.weekday() >= 5:
        status = "weekend"
    elif not a.no_scan and (a.force or not f.exists() or json.loads(f.read_text())["scan_date"] != today.isoformat()
                            or json.loads(f.read_text())["n_symbols"] < MIN_SYMBOLS):
        # ยังไม่มีผลรอบปิดตลาด หรือมีแต่ตอนนั้น Yahoo ยังไม่มีราคาวันนี้ -> สแกนใหม่
        db.SNAP_DIR.mkdir(exist_ok=True)
        db.do_scan("close")
        if db.state["error"]:
            status = "scan_error"
        elif f.exists() and json.loads(f.read_text())["n_symbols"] < MIN_SYMBOLS:
            # Yahoo ส่งข้อมูลมาไม่ครบ (มักเกิดเมื่อถูกจำกัดการดึงข้อมูล) -> ให้ลองใหม่
            status = "scan_error"
            db.state["error"] = f"ได้ข้อมูลแค่ {json.loads(f.read_text())['n_symbols']} หุ้น"
    summary = {"status": status, "today": today.isoformat(), "error": db.state["error"]}
    if f.exists():
        snap = json.loads(f.read_text())
        summary.update(
            snapshot=sid, scan_date=snap["scan_date"], data_is_today=snap["scan_date"] == today.isoformat(),
            counts={k: len(snap.get(k) or []) for k in ("breakout", "macd_zero", "macd_signal", "range_break", "reversal")},
            symbols={k: [x["symbol"] for x in (snap.get(k) or [])]
                     for k in ("breakout", "macd_zero", "macd_signal", "range_break", "reversal")})
    summary.update(build_site())
    summary["site"] = str(SITE)
    print(json.dumps(summary, ensure_ascii=False))
    return 1 if status == "scan_error" else 0  # ให้ GitHub Actions รู้ว่าต้องลองใหม่


if __name__ == "__main__":
    sys.exit(main())
