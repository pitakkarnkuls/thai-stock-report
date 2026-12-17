"""รายชื่อหุ้นในจักรวาลการคัดกรอง

- SET50 / SET100: รายชื่อตายตัวด้านล่าง (ปรับทุก 6 เดือน ควรตรวจสอบกับ set.or.th แล้วแก้ไขไฟล์นี้)
- ALL: หุ้นทั้งตลาด SET + mai ดึงจาก Yahoo Finance อัตโนมัติ (แคชไว้ 7 วันใน cache/)
  ตัด DR, NVDR (-R), กระดานต่างประเทศ (-F), หุ้นบุริมสิทธิ (-P), warrant (-W) ออก
หุ้นที่ไม่มีข้อมูลใน Yahoo Finance จะถูกข้ามโดยอัตโนมัติ
หรือใช้ไฟล์ของคุณเองด้วย --tickers-file my_list.txt (หนึ่งชื่อต่อบรรทัด)
"""
from __future__ import annotations

import datetime as dt
import json
import re
import sys
from pathlib import Path

SET50 = [
    "ADVANC", "AOT", "AWC", "BANPU", "BBL", "BCP", "BDMS", "BEM", "BGRIM", "BH",
    "BJC", "BTS", "CBG", "CCET", "CENTEL", "COM7", "CPALL", "CPAXT", "CPF", "CPN",
    "CRC", "DELTA", "EGCO", "GLOBAL", "GPSC", "GULF", "HMPRO", "ITC", "IVL", "KBANK",
    "KKP", "KTB", "KTC", "LH", "MINT", "MTC", "OR", "OSP", "PTT", "PTTEP",
    "PTTGC", "RATCH", "SCB", "SCC", "SCGP", "TCAP", "TIDLOR", "TISCO", "TLI", "TOP",
    "TRUE", "TTB", "WHA",
]

SET100_EXTRA = [
    "AAV", "AEONTS", "AMATA", "AP", "AURA", "BA", "BAM", "BCH", "BCPG", "BLA",
    "BPP", "BTG", "CHG", "CK", "CKP", "DOHOME", "EA", "ERW", "GUNKUL", "HANA",
    "ICHI", "JMART", "JMT", "KCE", "M", "MEGA", "ONEE", "PLANB", "PR9", "PTG",
    "QH", "RCL", "SAWAD", "SIRI", "SISB", "SJWD", "SPALI", "SPRC", "STA", "STGT",
    "TASCO", "TFG", "THANI", "TOA", "TU", "VGI", "WHAUP", "SAPPE", "BEC", "SNNP",
]

UNIVERSES = {
    "SET50": SET50,
    "SET100": SET50 + SET100_EXTRA,
}

CACHE = Path(__file__).parent / "cache" / "all_market.json"
_DR = re.compile(r"[A-Z0-9]*[A-Z][A-Z0-9]*(01|03|06|11|13|19|23|80)")


def _is_ordinary(base: str) -> bool:
    if "-" in base:                      # -R NVDR, -F ต่างประเทศ, -P บุริมสิทธิ, -W warrant
        return False
    if len(base) >= 4 and _DR.fullmatch(base):  # DR เช่น NVDA80, BABA01, SP50001
        return False
    return True


def all_market(refresh: bool = False) -> list[str]:
    """หุ้นสามัญทั้งตลาด SET + mai (เรียงตาม market cap มากไปน้อย)"""
    if CACHE.exists() and not refresh:
        c = json.loads(CACHE.read_text())
        if dt.date.fromisoformat(c["date"]) > dt.date.today() - dt.timedelta(days=7):
            return c["symbols"]
    try:
        import yfinance as yf
        from yfinance import EquityQuery
        q = EquityQuery("eq", ["exchange", "SET"])
        rows, off = [], 0
        while True:
            r = yf.screen(q, offset=off, size=250, sortField="intradaymarketcap", sortAsc=False)
            qs = r.get("quotes", [])
            rows += qs
            if len(qs) < 250:
                break
            off += 250
        syms = [x["symbol"][:-3] for x in rows if x["symbol"].endswith(".BK")]
        syms = list(dict.fromkeys(s for s in syms if _is_ordinary(s)))
        if len(syms) < 300:
            raise RuntimeError(f"ได้รายชื่อเพียง {len(syms)} ตัว")
        CACHE.parent.mkdir(exist_ok=True)
        CACHE.write_text(json.dumps({"date": dt.date.today().isoformat(), "symbols": syms}))
        return syms
    except Exception as e:
        if CACHE.exists():
            print(f"ดึงรายชื่อทั้งตลาดไม่สำเร็จ ({e}) ใช้รายชื่อเดิมในแคช", file=sys.stderr)
            return json.loads(CACHE.read_text())["symbols"]
        raise


def get_universe(name: str) -> list[str]:
    if name == "ALL":
        return list(dict.fromkeys(all_market() + UNIVERSES["SET100"]))
    return UNIVERSES[name]
