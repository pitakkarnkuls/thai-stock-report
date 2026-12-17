"""ระบบสแกนหุ้นทางเทคนิค 5 ระบบ

ระบบ 1  breakout  : หุ้นเพิ่งเริ่มขาขึ้น
    - ราคาปิดเพิ่งข้ามขึ้นเหนือ EMA200 (TF Day) วันนี้ หรือเบรคมาไม่เกิน 5 วัน (วันที่เบรค = วันที่ 1)
      และปิดเหนือเส้นต่อเนื่องทุกวันจนถึงวันที่สแกน
    - RSI(14) > 55
    - MACD(12,26,9) เป็นบวก (ค่าเริ่มต้น: เส้น MACD > 0)

ระบบ 2  macd_zero   : เส้น MACD (TF Day) เพิ่งตัดเส้น 0 ขึ้น ภายใน 5 วัน (วันที่ตัด = วันที่ 1) และยังอยู่เหนือ 0
                        และ RSI(14) > 55 (ระบบ 3 ก็ใช้ RSI > 55 เช่นกัน)
ระบบ 3  macd_signal : MACD เพิ่งเป็นบวก = Histogram (MACD - Signal) เพิ่งเป็นบวก / MACD ตัด Signal ขึ้น ภายใน 5 วัน

ระบบ 4  range_break : เบรคกรอบราคาบนสุด 2 สัปดาห์
    - ราคาปิดวันนี้สูงกว่า High สูงสุดของ 10 วันทำการก่อนหน้า (ไม่นับวันนี้)
    - ราคาปิดอยู่เหนือ EMA200 (TF Day)
    - RSI(14) > 60

ระบบ 5  reversal  : หุ้นขาลงที่อาจกลับตัว
    - เป็นขาลง: ราคาปิด < SMA50 และ SMA50 ลาดลง (ต่ำกว่าเมื่อ 20 วันก่อน)
    - ราคาน่าจะหยุดลง: วันนี้ไม่ทำ Low ใหม่ (Low ≥ Low เมื่อวาน) หรือปิดสูงกว่าเมื่อวาน
    - ราคาถ่างจาก SMA10 (TF Day) ลงมาเกิน 5%
    - RSI(14) รายวัน < 30
    - เกิด Bullish Divergence ใน TF 60 นาที ในวันที่สแกน
      (ราคาทำ Low ต่ำกว่า Low เดิม แต่ RSI(14) 60 นาทีทำจุดต่ำที่สูงกว่า)

ทุกตัวเลขปรับได้ที่ CONFIG ด้านล่าง หรือผ่าน command line

ตัวอย่าง:
    python scans.py                          # สแกนทุกระบบ ด้วยข้อมูลวันล่าสุด
    python scans.py --scan breakout
    python scans.py --date 2026-10-15        # สแกนย้อนหลัง ณ วันที่กำหนด
    python scans.py --explain PTT KBANK      # ดูว่าหุ้นแต่ละตัวผ่าน/ไม่ผ่านเงื่อนไขไหน
"""
from __future__ import annotations

import argparse
import datetime as dt
import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf

from universe import UNIVERSES, get_universe

logging.getLogger("yfinance").setLevel(logging.CRITICAL)
import warnings  # noqa: E402
warnings.filterwarnings("ignore", category=RuntimeWarning)  # หารศูนย์ในหุ้นที่ไม่มีการซื้อขาย

BASE = Path(__file__).parent
CACHE_DIR = BASE / "cache"
OUT_DIR = BASE / "output"

CONFIG = {
    "rsi_len": 14,
    "min_turnover": 10.0,          # มูลค่าซื้อขายเฉลี่ย 20 วัน ขั้นต่ำ (ล้านบาท/วัน)
    "breakout": {
        "ma_type": "ema",          # ema หรือ sma
        "ma_len": 200,
        "max_days": 5,             # เบรคมาไม่เกินกี่วัน (วันที่เบรคนับเป็นวันที่ 1)
        "rsi_min": 55,
        "macd_mode": "line",       # line = เส้น MACD > 0 · hist = MACD > Signal · both = ทั้งสองอย่าง
    },
    "macd": {
        "fast": 12, "slow": 26, "signal": 9,
        "max_days": 5,             # ระบบ 2 และ 3: ตัดขึ้นมาไม่เกินกี่วัน (วันที่ตัด = วันที่ 1)
        "rsi_min": 55,             # ระบบ 2 และ 3: RSI(14) รายวันต้องมากกว่าค่านี้
    },
    "range_break": {
        "lookback": 10,            # กรอบราคา 2 สัปดาห์ = 10 วันทำการก่อนหน้า (ไม่นับวันที่สแกน)
        "ma_len": 200,             # ราคาปิดต้องอยู่เหนือ EMA200
        "rsi_min": 60,
    },
    "reversal": {
        "trend_sma": 50,           # นิยามขาลง: ปิด < SMA50 และ SMA50 ต่ำกว่าเมื่อ N วันก่อน
        "trend_lookback": 20,
        "sma_fast": 10,
        "max_dist": -5.0,          # (ราคาปิด / SMA10 - 1) ต้อง ≤ -5%
        "rsi_max": 30,
        # divergence 60 นาที
        "pivot_left": 3,           # จุดต่ำ (pivot low) = Low ต่ำสุดเมื่อเทียบ 3 แท่งก่อนหน้า
        "pivot_right": 1,          # และมีแท่งถัดไปอย่างน้อย 1 แท่งที่ Low สูงกว่า (ยืนยันจุดต่ำ)
        "div_min_gap": 4,          # ระยะห่างระหว่างจุดต่ำ 2 จุด (จำนวนแท่ง 60 นาที)
        "div_max_gap": 70,         # ~10 วันทำการ
        "div_p1_rsi_max": 40,      # RSI ที่จุดต่ำแรกควรอยู่ในโซนอ่อนแรง
    },
}


# ================================================================ อินดิเคเตอร์
def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n).mean()


def rsi(s: pd.Series, n: int = 14) -> pd.Series:
    """RSI แบบ Wilder (ตรงกับ TradingView / Settrade)"""
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    rs = up / dn
    out = 100 - 100 / (1 + rs)
    return out.where(dn != 0, 100.0)


def ema(s: pd.Series, n: int) -> pd.Series:
    """EMA แบบมาตรฐาน (alpha = 2/(n+1)) เหมือน TradingView; ใช้ข้อมูลย้อนหลัง 5 ปีเพื่อให้ค่านิ่ง"""
    return s.ewm(span=n, adjust=False, min_periods=n).mean()


def ma_label(c: dict) -> str:
    return f"{c['ma_type'].upper()}{c['ma_len']}"


def macd(s: pd.Series, fast=12, slow=26, sig=9):
    line = s.ewm(span=fast, adjust=False).mean() - s.ewm(span=slow, adjust=False).mean()
    signal = line.ewm(span=sig, adjust=False).mean()
    return line, signal, line - signal


# ================================================================ ข้อมูล
def _download(symbols, **kw) -> pd.DataFrame:
    """ดาวน์โหลดเป็นชุด ๆ ละ 150 ตัว (หุ้นทั้งตลาด ~900 ตัว) แล้วรวมกัน"""
    parts = []
    for i in range(0, len(symbols), 150):
        chunk = [f"{s}.BK" for s in symbols[i:i + 150]]
        # auto_adjust=False = ราคาซื้อขายจริง (ไม่ปรับย้อนหลังตามเงินปันผล) ให้ตรงกับ Settrade Streaming
        part = yf.download(chunk, auto_adjust=False, progress=False, group_by="column", threads=True, **kw)
        if part is not None and len(part):
            parts.append(part)
    if not parts:
        return pd.DataFrame()
    return pd.concat(parts, axis=1).sort_index()


def _split(raw: pd.DataFrame, symbols: list[str]) -> dict[str, pd.DataFrame]:
    out = {}
    for s in symbols:
        t = f"{s}.BK"
        try:
            d = raw.xs(t, axis=1, level=1)[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])
        except KeyError:
            continue
        if len(d):
            out[s] = d
    return out


def load_daily(symbols, asof: dt.date | None, refresh: bool) -> dict[str, pd.DataFrame]:
    CACHE_DIR.mkdir(exist_ok=True)
    key = asof or dt.date.today()
    cache = CACHE_DIR / f"daily5y_raw_{key}.pkl"
    raw = None
    if cache.exists() and not refresh:
        raw = pd.read_pickle(cache)
        have = {c.replace(".BK", "") for c in raw.columns.get_level_values(1)}
        if len(set(symbols) - have) > max(3, len(symbols) * 0.05):  # หุ้นที่ไม่มีข้อมูลยอมให้ขาดได้
            raw = None
    if raw is None:
        print(f"ดึงข้อมูลรายวัน {len(symbols)} หุ้น ...", file=sys.stderr)
        kw = dict(period="5y") if asof is None else dict(start=asof - dt.timedelta(days=5 * 365),
                                                         end=asof + dt.timedelta(days=1))
        raw = _download(symbols, interval="1d", **kw)
        raw.to_pickle(cache)
    data = _split(raw, symbols)
    if asof:
        data = {s: d[d.index.date <= asof] for s, d in data.items()}
    return data


def load_hourly(symbols, asof: dt.date | None) -> dict[str, pd.DataFrame]:
    if not symbols:
        return {}
    print(f"ดึงข้อมูล 60 นาที {len(symbols)} หุ้น ...", file=sys.stderr)
    kw = dict(period="60d") if asof is None else dict(start=asof - dt.timedelta(days=75),
                                                      end=asof + dt.timedelta(days=1))
    raw = _download(symbols, interval="60m", **kw)
    data = _split(raw, symbols)
    # ตัดแท่งที่ไม่มีการซื้อขาย (เช่นช่วงพักเที่ยง) ออก
    return {s: d[d["Volume"] > 0] for s, d in data.items()}


# ================================================================ ระบบ 1: เพิ่งเริ่มขาขึ้น
def check_breakout(d: pd.DataFrame, cfg=CONFIG) -> dict:
    c = cfg["breakout"]
    close = d["Close"]
    s200 = (ema if c["ma_type"] == "ema" else sma)(close, c["ma_len"])
    lbl = ma_label(c)
    r = rsi(close, cfg["rsi_len"])
    m_line, m_sig, m_hist = macd(close)

    above = (close > s200) & s200.notna()
    run = 0  # จำนวนวันติดต่อกันที่ปิดเหนือเส้น 200 วัน นับจากวันล่าสุด (วันที่เบรค = 1)
    for v in above.iloc[::-1]:
        if not v:
            break
        run += 1
    had_below = run < above[s200.notna()].size  # ก่อนหน้านั้นต้องเคยอยู่ใต้เส้น
    break_idx = len(close) - run if run else None
    below_before = int((~above.iloc[max(0, (break_idx or 0) - 20):break_idx or 0]).sum()) if run else 0
    vol_ratio = (d["Volume"].iloc[break_idx] / d["Volume"].iloc[break_idx - 20:break_idx].mean()
                 if run and break_idx >= 20 else np.nan)

    mode = c["macd_mode"]
    macd_ok = {"line": m_line.iloc[-1] > 0, "hist": m_hist.iloc[-1] > 0,
               "both": m_line.iloc[-1] > 0 and m_hist.iloc[-1] > 0}[mode]
    macd_lbl = {"line": "MACD > 0", "hist": "MACD > Signal", "both": "MACD > 0 และ > Signal"}[mode]

    checks = [
        (f"เบรค {lbl} วันนี้ หรือมาไม่เกิน {c['max_days']} วัน และยังปิดเหนือเส้น",
         f"วันที่ {run}" if run else "อยู่ใต้เส้น", bool(run) and had_below and run <= c["max_days"]),
        (f"RSI({cfg['rsi_len']}) > {c['rsi_min']}", f"{r.iloc[-1]:.1f}", r.iloc[-1] > c["rsi_min"]),
        (macd_lbl, f"{m_line.iloc[-1]:.3f} / sig {m_sig.iloc[-1]:.3f}", bool(macd_ok)),
    ]
    return {
        "pass": all(x[2] for x in checks), "checks": checks,
        "info": {
            "close": close.iloc[-1], "ma": s200.iloc[-1], "ma_label": lbl,
            "pct_above_ma": (close.iloc[-1] / s200.iloc[-1] - 1) * 100,
            "days_since_break": run if run else None,
            "break_date": close.index[break_idx].date() if run else None,
            "below_days_before_20": below_before,
            "break_vol_x20d": vol_ratio,
            "ma_slope_20d_pct": (s200.iloc[-1] / s200.iloc[-21] - 1) * 100,
            "rsi": r.iloc[-1], "macd": m_line.iloc[-1], "macd_signal": m_sig.iloc[-1],
        },
        "series": {"close": close, "sma": s200, "break_idx": break_idx},
    }


# ================================================================ ระบบ 2 และ 3: MACD
MACD_KINDS = {
    "macd_zero": ("เส้น MACD ตัด 0 ขึ้น", "line"),
    "macd_signal": ("MACD เพิ่งเป็นบวก (ตัด Signal ขึ้น / Histogram > 0)", "hist"),
}


def check_macd(d: pd.DataFrame, kind: str, cfg=CONFIG) -> dict:
    c = cfg["macd"]
    close = d["Close"]
    line, sig, hist = macd(close, c["fast"], c["slow"], c["signal"])
    ser = line if MACD_KINDS[kind][1] == "line" else hist
    r = rsi(close, cfg["rsi_len"])
    e200 = ema(close, 200)
    run = 0
    for v in ser.iloc[::-1]:
        if not v > 0:
            break
        run += 1
    cross_idx = len(close) - run if run else None
    ok = 1 <= run <= c["max_days"] and run < len(ser)
    checks = [(f"{MACD_KINDS[kind][0]} ภายใน {c['max_days']} วัน และยังเป็นบวก",
               f"วันที่ {run}" if run else "ยังติดลบ", bool(ok)),
              (f"RSI({cfg['rsi_len']}) > {c['rsi_min']}", f"{r.iloc[-1]:.1f}", bool(r.iloc[-1] > c["rsi_min"]))]
    return {
        "pass": all(x[2] for x in checks), "checks": checks,
        "info": {
            "close": close.iloc[-1], "days_since_cross": run if run else None,
            "cross_date": close.index[cross_idx].date() if run else None,
            "chg_since_cross_pct": (close.iloc[-1] / close.iloc[cross_idx - 1] - 1) * 100 if run and cross_idx else None,
            "macd": line.iloc[-1], "macd_signal": sig.iloc[-1], "hist": hist.iloc[-1],
            "rsi": r.iloc[-1], "above_ema200": bool(close.iloc[-1] > e200.iloc[-1]) if e200.iloc[-1] == e200.iloc[-1] else None,
            "pct_vs_ema200": (close.iloc[-1] / e200.iloc[-1] - 1) * 100,
        },
        "series": {"close": close, "line": line, "signal": sig, "hist": hist, "cross_idx": cross_idx},
        "now": float(ser.iloc[-1]), "prev": float(ser.iloc[-2]),
    }


# ================================================================ ระบบ 4: เบรคกรอบบน 2 สัปดาห์
def check_range_break(d: pd.DataFrame, cfg=CONFIG) -> dict:
    c = cfg["range_break"]
    n = c["lookback"]
    close, high, low = d["Close"], d["High"], d["Low"]
    box = d.iloc[-n - 1:-1]  # 10 วันทำการก่อนหน้า ไม่นับวันนี้
    box_high, box_low = float(box["High"].max()), float(box["Low"].min())
    e200 = ema(close, c["ma_len"])
    r = rsi(close, cfg["rsi_len"])
    m_line, m_sig, _ = macd(close)
    last = close.iloc[-1]
    vol20 = d["Volume"].iloc[-21:-1].mean()
    checks = [
        (f"ราคาปิดเบรค High สูงสุด {n} วันก่อนหน้า", f"ปิด {last:.2f} / กรอบบน {box_high:.2f}", bool(last > box_high)),
        (f"ราคาปิดเหนือ EMA{c['ma_len']}", f"{e200.iloc[-1]:.2f}",
         bool(e200.iloc[-1] == e200.iloc[-1] and last > e200.iloc[-1])),
        (f"RSI({cfg['rsi_len']}) > {c['rsi_min']}", f"{r.iloc[-1]:.1f}", bool(r.iloc[-1] > c["rsi_min"])),
    ]
    return {
        "pass": all(x[2] for x in checks), "checks": checks,
        "info": {
            "close": last, "box_high": box_high, "box_low": box_low,
            "box_width_pct": (box_high / box_low - 1) * 100,
            "pct_above_box": (last / box_high - 1) * 100,
            "high_date": box["High"].idxmax().date(),
            "ema200": e200.iloc[-1], "pct_vs_ema200": (last / e200.iloc[-1] - 1) * 100,
            "rsi": r.iloc[-1], "macd": m_line.iloc[-1], "macd_signal": m_sig.iloc[-1],
            "chg_1d_pct": (last / close.iloc[-2] - 1) * 100,
            "vol_x20d": d["Volume"].iloc[-1] / vol20 if vol20 else None,
        },
        "series": {"close": close, "high": high, "low": low, "ema": e200,
                   "box_start": len(close) - n - 1, "box_high": box_high, "box_low": box_low},
    }


# ================================================================ ระบบ 5: ขาลงที่อาจกลับตัว
def check_reversal_daily(d: pd.DataFrame, cfg=CONFIG) -> dict:
    c = cfg["reversal"]
    close, low = d["Close"], d["Low"]
    s_tr = sma(close, c["trend_sma"])
    s_fast = sma(close, c["sma_fast"])
    r = rsi(close, cfg["rsi_len"])
    dist = (close.iloc[-1] / s_fast.iloc[-1] - 1) * 100

    downtrend = close.iloc[-1] < s_tr.iloc[-1] and s_tr.iloc[-1] < s_tr.iloc[-1 - c["trend_lookback"]]
    no_new_low = low.iloc[-1] >= low.iloc[-2]
    up_close = close.iloc[-1] > close.iloc[-2]

    checks = [
        (f"ขาลง: ปิด < SMA{c['trend_sma']} และ SMA{c['trend_sma']} ลาดลง",
         f"ปิด {close.iloc[-1]:.2f} / SMA {s_tr.iloc[-1]:.2f}", bool(downtrend)),
        ("หยุดลง: ไม่ทำ Low ใหม่ หรือปิดสูงกว่าเมื่อวาน",
         ("ไม่ทำ Low ใหม่ " if no_new_low else "") + ("ปิดบวก" if up_close else "") or "ยังลงต่อ",
         bool(no_new_low or up_close)),
        (f"ถ่างจาก SMA{c['sma_fast']} ≤ {c['max_dist']}%", f"{dist:.1f}%", dist <= c["max_dist"]),
        (f"RSI({cfg['rsi_len']}) รายวัน < {c['rsi_max']}", f"{r.iloc[-1]:.1f}", r.iloc[-1] < c["rsi_max"]),
    ]
    return {
        "pass": all(x[2] for x in checks), "checks": checks,
        "info": {"close": close.iloc[-1], "sma10": s_fast.iloc[-1], "dist_sma10_pct": dist,
                 "rsi": r.iloc[-1], "chg_1d_pct": (close.iloc[-1] / close.iloc[-2] - 1) * 100,
                 "chg_20d_pct": (close.iloc[-1] / close.iloc[-21] - 1) * 100},
        "series": {"close": close, "sma": s_fast},
    }


def pivot_lows(low: pd.Series, left: int, right: int) -> list[int]:
    v = low.to_numpy()
    out = []
    for i in range(left, len(v) - right):
        if v[i] <= v[i - left:i].min() and v[i] < v[i + 1:i + 1 + right].min():
            out.append(i)
    return out


def check_divergence(h: pd.DataFrame, scan_date: dt.date, cfg=CONFIG) -> dict:
    """Bullish divergence 60 นาที: จุดต่ำที่ 2 (P2) ต้องเกิดในวันที่สแกน"""
    c = cfg["reversal"]
    h = h[h.index.date <= scan_date]
    if len(h) < 40:
        return {"pass": False, "detail": "ข้อมูล 60 นาทีไม่พอ"}
    r = rsi(h["Close"], cfg["rsi_len"])
    low = h["Low"]
    piv = pivot_lows(low, c["pivot_left"], c["pivot_right"])
    dates = h.index.date
    today = [i for i in piv if dates[i] == scan_date]
    if not today:
        return {"pass": False, "detail": "วันนี้ยังไม่มีจุดต่ำ 60 นาทีที่ยืนยันแล้ว", "h": h, "rsi": r}
    best = None
    for p2 in reversed(today):
        for p1 in reversed([i for i in piv if c["div_min_gap"] <= p2 - i <= c["div_max_gap"]]):
            if low.iloc[p2] < low.iloc[p1] and r.iloc[p2] > r.iloc[p1] and r.iloc[p1] <= c["div_p1_rsi_max"]:
                best = (p1, p2)
                break
        if best:
            break
    if not best:
        p2 = today[-1]
        return {"pass": False, "h": h, "rsi": r,
                "detail": f"จุดต่ำวันนี้ {low.iloc[p2]:.2f} (RSI {r.iloc[p2]:.1f}) ไม่เกิด divergence กับจุดต่ำก่อนหน้า"}
    p1, p2 = best
    return {
        "pass": True, "h": h, "rsi": r, "p1": p1, "p2": p2,
        "detail": (f"Low {h.index[p1]:%d/%m %H:%M} {low.iloc[p1]:.2f} (RSI {r.iloc[p1]:.1f}) → "
                   f"{h.index[p2]:%d/%m %H:%M} {low.iloc[p2]:.2f} (RSI {r.iloc[p2]:.1f})"),
    }


# ================================================================ รันสแกน
def turnover_mb(d: pd.DataFrame) -> float:
    return float((d["Close"] * d["Volume"]).iloc[-20:].mean() / 1e6)


def run(symbols, scans, asof, refresh, cfg=CONFIG, explain=False, near_miss=False):
    """near_miss=True: เก็บผลทุกหุ้นไว้ใน results["all"] และตรวจ divergence ให้หุ้นที่ผ่านเงื่อนไขรายวัน ≥ 3 ข้อด้วย"""
    daily = load_daily(symbols, asof, refresh)
    if not daily:
        raise RuntimeError("ไม่พบข้อมูลรายวัน")
    # วันที่สแกน = วันล่าสุดที่หุ้นอย่างน้อยครึ่งหนึ่งมีข้อมูลแล้ว (กัน Yahoo อัปเดตมาแค่ไม่กี่ตัว
    # แล้วทำให้หุ้นที่เหลือถูกข้ามทั้งหมด) และตัดแท่งที่เกินวันนั้นออก
    lasts = sorted((d.index[-1].date() for d in daily.values()), reverse=True)
    scan_date = lasts[len(lasts) // 2]
    daily = {s: d[d.index.date <= scan_date] for s, d in daily.items()}
    results = {"scan_date": scan_date, "breakout": [], "range_break": [], "reversal": [], "macd_zero": [], "macd_signal": [],
               "explain": {}, "all": {}}
    rev_candidates = {}

    for sym, d in daily.items():
        if len(d) < cfg["breakout"]["ma_len"] + 30 or d.index[-1].date() != scan_date:
            continue
        liq = turnover_mb(d)
        liq_ok = liq >= cfg["min_turnover"]
        if "breakout" in scans:
            b = check_breakout(d, cfg)
            if explain:
                results["explain"].setdefault(sym, {})["breakout"] = b
            if b["pass"] and liq_ok:
                results["breakout"].append({"symbol": sym, "turnover_mb": liq, **b})
        mk = {}
        for kind in MACD_KINDS:
            if kind in scans:
                m = mk[kind] = check_macd(d, kind, cfg)
                if explain:
                    results["explain"].setdefault(sym, {})[kind] = m
                if m["pass"] and liq_ok:
                    results[kind].append({"symbol": sym, "turnover_mb": liq, **m})
        rb = None
        if "range_break" in scans:
            rb = check_range_break(d, cfg)
            if explain:
                results["explain"].setdefault(sym, {})["range_break"] = rb
            if rb["pass"] and liq_ok:
                results["range_break"].append({"symbol": sym, "turnover_mb": liq, **rb})
        if "reversal" in scans:
            rv = check_reversal_daily(d, cfg)
            if explain:
                results["explain"].setdefault(sym, {})["reversal"] = rv
            if (rv["pass"] and liq_ok) or explain:
                rev_candidates[sym] = (rv, liq)
        if explain:
            results["explain"][sym]["turnover"] = (liq, liq_ok)
        if near_miss:
            results["all"][sym] = {"turnover_mb": liq, "liq_ok": liq_ok,
                                   "breakout": b if "breakout" in scans else None,
                                   "macd_zero": mk.get("macd_zero"), "macd_signal": mk.get("macd_signal"),
                                   "range_break": rb, "reversal": rv if "reversal" in scans else None}
            if "reversal" in scans and sum(x[2] for x in rv["checks"]) >= 3:
                rev_candidates[sym] = (rv, liq)

    if rev_candidates:
        need = [s for s, (rv, _) in rev_candidates.items() if rv["pass"] or explain or near_miss]
        hourly = load_hourly(need, asof)
        for sym in need:
            rv, liq = rev_candidates[sym]
            div = (check_divergence(hourly[sym], scan_date, cfg) if sym in hourly
                   else {"pass": False, "detail": "ไม่มีข้อมูล 60 นาที"})
            rv["checks"].append(("Bullish divergence 60 นาที ในวันที่สแกน", div["detail"], div["pass"]))
            rv["pass"] = all(x[2] for x in rv["checks"])
            rv["div"] = div
            if rv["pass"] and liq >= cfg["min_turnover"]:
                results["reversal"].append({"symbol": sym, "turnover_mb": liq, **rv})

    results["breakout"].sort(key=lambda x: (x["info"]["days_since_break"], -x["info"]["rsi"]))
    for kind in MACD_KINDS:
        results[kind].sort(key=lambda x: (x["info"]["days_since_cross"], -x["info"]["rsi"]))
    results["range_break"].sort(key=lambda x: -x["info"]["pct_above_box"])
    results["reversal"].sort(key=lambda x: x["info"]["rsi"])
    return results


def print_results(res):
    print(f"\nวันที่สแกน: {res['scan_date']:%d/%m/%Y}")
    if "breakout_ran" in res:
        print(f"\n■ ระบบ 1 · หุ้นเพิ่งเริ่มขาขึ้น — พบ {len(res['breakout'])} ตัว")
        for x in res["breakout"]:
            i = x["info"]
            print(f"  {x['symbol']:<8} ปิด {i['close']:>8.2f}  เบรควันที่ {i['days_since_break']} ({i['break_date']:%d/%m})"
                  f"  {i['ma_label']} {i['ma']:.2f} ({i['pct_above_ma']:+.1f}%)  RSI {i['rsi']:.1f}  MACD {i['macd']:+.3f}"
                  f"  Vol วันเบรค {i['break_vol_x20d']:.1f}x  มูลค่า {x['turnover_mb']:.0f} ลบ.")
    print_macd(res)
    if "range_break_ran" in res:
        print(f"\n■ ระบบ 4 · เบรคกรอบบน {CONFIG['range_break']['lookback']} วัน — พบ {len(res['range_break'])} ตัว")
        for x in res["range_break"]:
            i = x["info"]
            vol = f"{i['vol_x20d']:.1f}x" if i["vol_x20d"] else "-"
            print(f"  {x['symbol']:<8} ปิด {i['close']:>8.2f}  กรอบบน {i['box_high']:.2f} ({i['pct_above_box']:+.1f}%)"
                  f"  กรอบกว้าง {i['box_width_pct']:.1f}%  เทียบ EMA200 {i['pct_vs_ema200']:+.1f}%  RSI {i['rsi']:.1f}"
                  f"  Vol {vol}  มูลค่า {x['turnover_mb']:.0f} ลบ.")
    if "reversal_ran" in res:
        print(f"\n■ ระบบ 5 · หุ้นขาลงที่อาจกลับตัว — พบ {len(res['reversal'])} ตัว")
        for x in res["reversal"]:
            i = x["info"]
            print(f"  {x['symbol']:<8} ปิด {i['close']:>8.2f}  ห่าง SMA10 {i['dist_sma10_pct']:+.1f}%"
                  f"  RSI {i['rsi']:.1f}  20 วัน {i['chg_20d_pct']:+.1f}%  มูลค่า {x['turnover_mb']:.0f} ลบ.")
            print(f"           divergence: {x['div']['detail']}")


def print_macd(res):
    for kind, no in (("macd_zero", 2), ("macd_signal", 3)):
        if f"{kind}_ran" not in res:
            continue
        print(f"\n■ ระบบ {no} · {MACD_KINDS[kind][0]} — พบ {len(res[kind])} ตัว")
        for x in res[kind]:
            i = x["info"]
            print(f"  {x['symbol']:<8} ปิด {i['close']:>8.2f}  ตัดวันที่ {i['days_since_cross']} ({i['cross_date']:%d/%m})"
                  f"  MACD {i['macd']:+.3f} Signal {i['macd_signal']:+.3f}  RSI {i['rsi']:.1f}"
                  f"  เทียบ EMA200 {i['pct_vs_ema200']:+.1f}%  มูลค่า {x['turnover_mb']:.0f} ลบ.")


def print_explain(res, cfg=CONFIG):
    for sym, e in res["explain"].items():
        liq, ok = e["turnover"]
        print(f"\n━━ {sym}  (มูลค่าซื้อขายเฉลี่ย {liq:.0f} ลบ./วัน {'✓' if ok else '✗ ต่ำกว่า ' + str(cfg['min_turnover'])})")
        for key, title in (("breakout", "ระบบ 1 เพิ่งเริ่มขาขึ้น"), ("macd_zero", "ระบบ 2 MACD ตัด 0 ขึ้น"),
                           ("macd_signal", "ระบบ 3 MACD เพิ่งเป็นบวก"), ("range_break", "ระบบ 4 เบรคกรอบบน 2 สัปดาห์"),
                           ("reversal", "ระบบ 5 อาจกลับตัว")):
            if key not in e:
                continue
            r = e[key]
            print(f"  {title}: {'ผ่าน ✓' if r['pass'] and ok else 'ไม่ผ่าน'}")
            for name, val, p in r["checks"]:
                print(f"    {'✓' if p else '✗'} {name}: {val}")


def main():
    p = argparse.ArgumentParser(description="สแกนหุ้นไทย: เพิ่งเริ่มขาขึ้น / ขาลงที่อาจกลับตัว")
    p.add_argument("--scan", choices=["breakout", "macd_zero", "macd_signal", "range_break", "reversal", "all"],
                   default="all", help="breakout=ระบบ1 macd_zero=ระบบ2 macd_signal=ระบบ3 range_break=ระบบ4 reversal=ระบบ5")
    p.add_argument("--universe", choices=list(UNIVERSES) + ["ALL"], default="SET100",
                   help="ALL = หุ้นทั้งตลาด SET + mai")
    p.add_argument("--tickers-file", help="ไฟล์รายชื่อหุ้นของคุณเอง (บรรทัดละตัว)")
    p.add_argument("--date", help="สแกนย้อนหลัง ณ วันที่ YYYY-MM-DD (ข้อมูล 60 นาทีย้อนได้ ~2 ปี)")
    p.add_argument("--explain", nargs="+", metavar="SYMBOL", help="แสดงผลทุกเงื่อนไขของหุ้นที่ระบุ")
    p.add_argument("--min-turnover", type=float, help="ล้านบาท/วัน (ค่าเริ่มต้น 10)")
    p.add_argument("--max-days", type=int, help="ระบบ 1: เบรคมาไม่เกินกี่วัน (ค่าเริ่มต้น 5)")
    p.add_argument("--rsi-min", type=float, help="ระบบ 1: RSI ขั้นต่ำ (ค่าเริ่มต้น 55)")
    p.add_argument("--ma-type", choices=["ema", "sma"], help="ระบบ 1: ชนิดเส้น 200 วัน (ค่าเริ่มต้น ema)")
    p.add_argument("--macd-mode", choices=["line", "hist", "both"], help="ระบบ 1: นิยาม MACD เป็นบวก")
    p.add_argument("--max-dist", type=float, help="ระบบ 5: ระยะห่างจาก SMA10 เป็น %% (ค่าเริ่มต้น -5)")
    p.add_argument("--rsi-max", type=float, help="ระบบ 5: RSI สูงสุด (ค่าเริ่มต้น 30)")
    p.add_argument("--refresh", action="store_true")
    args = p.parse_args()

    cfg = CONFIG
    if args.min_turnover is not None:
        cfg["min_turnover"] = args.min_turnover
    for k in ("max_days", "rsi_min", "macd_mode", "ma_type"):
        if getattr(args, k) is not None:
            cfg["breakout"][k] = getattr(args, k)
    for k in ("max_dist", "rsi_max"):
        if getattr(args, k) is not None:
            cfg["reversal"][k] = getattr(args, k)

    if args.explain:
        symbols = [s.upper().replace(".BK", "") for s in args.explain]
    elif args.tickers_file:
        symbols = [l.strip().upper().replace(".BK", "") for l in Path(args.tickers_file).read_text().splitlines()
                   if l.strip() and not l.startswith("#")]
    else:
        symbols = get_universe(args.universe)
    symbols = list(dict.fromkeys(symbols))
    scans = ["breakout", "macd_zero", "macd_signal", "range_break", "reversal"] if args.scan == "all" else [args.scan]
    asof = dt.date.fromisoformat(args.date) if args.date else None

    res = run(symbols, scans, asof, args.refresh, cfg, explain=bool(args.explain))
    for s in scans:
        res[f"{s}_ran"] = True
    if args.explain:
        print(f"วันที่สแกน: {res['scan_date']:%d/%m/%Y}")
        print_explain(res, cfg)
        return
    print_results(res)

    from scan_report import write_scan_html
    OUT_DIR.mkdir(exist_ok=True)
    path = OUT_DIR / f"scan_{res['scan_date']:%Y%m%d}.html"
    write_scan_html(res, scans, cfg, path, len(symbols))
    print(f"\nรายงานพร้อมกราฟ: {path}")


if __name__ == "__main__":
    main()
