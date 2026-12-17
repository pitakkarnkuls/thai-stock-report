"""ระบบคัดกรองหุ้นไทย (Thai Stock Screener)

ดึงข้อมูลพื้นฐาน + ราคาจาก Yahoo Finance (ticker.BK) แล้วให้คะแนน 6 ปัจจัย
(Value, Quality, Growth, Momentum, Dividend, Low-Volatility) เทียบกันภายในกลุ่ม
จากนั้นรวมคะแนนตามน้ำหนักของกลยุทธ์ที่เลือก

ตัวอย่าง:
    python screener.py                              # SET100, กลยุทธ์ balanced
    python screener.py --strategy dividend --top 15
    python screener.py --universe SET50 --strategy value --max-pe 12 --min-roe 10
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import logging

import yfinance as yf

logging.getLogger("yfinance").setLevel(logging.CRITICAL)

from report import write_html
from universe import UNIVERSES

BASE = Path(__file__).parent
CACHE_DIR = BASE / "cache"
OUT_DIR = BASE / "output"

# ---------------------------------------------------------------- กลยุทธ์
# น้ำหนักของแต่ละปัจจัย (รวม = 1) + เงื่อนไขขั้นต่ำ (hard filter)
STRATEGIES = {
    "balanced": {
        "label": "สมดุล (Quality + Value + Momentum)",
        "weights": {"value": .25, "quality": .30, "growth": .15, "momentum": .15, "dividend": .10, "lowvol": .05},
        "filters": {"pe_positive": True},
    },
    "value": {
        "label": "หุ้นคุณค่า (ราคาถูก + พื้นฐานดี)",
        "weights": {"value": .55, "quality": .30, "dividend": .15},
        "filters": {"pe_positive": True, "max_de": 200},
    },
    "dividend": {
        "label": "หุ้นปันผลสูงและยั่งยืน",
        "weights": {"dividend": .50, "quality": .25, "lowvol": .15, "value": .10},
        "filters": {"pe_positive": True, "min_yield": 4.0, "max_payout": 100},
    },
    "growth": {
        "label": "หุ้นเติบโต",
        "weights": {"growth": .50, "quality": .25, "momentum": .25},
        "filters": {"min_rev_growth": 0.0},
    },
    "momentum": {
        "label": "หุ้นโมเมนตัม (แนวโน้มขาขึ้น)",
        "weights": {"momentum": .70, "quality": .15, "lowvol": .15},
        "filters": {"above_sma200": True},
    },
    "quality": {
        "label": "หุ้นคุณภาพ (ROE สูง หนี้ต่ำ)",
        "weights": {"quality": .65, "lowvol": .15, "value": .20},
        "filters": {"min_roe": 12.0},
    },
}

# คอลัมน์ที่ใช้คำนวณแต่ละปัจจัย: (ชื่อคอลัมน์, True = ยิ่งสูงยิ่งดี)
FACTORS = {
    "value": [("pe", False), ("pb", False), ("ev_ebitda", False)],
    "quality": [("roe", True), ("profit_margin", True), ("de", False)],
    "growth": [("rev_growth", True), ("eps_growth", True)],
    "momentum": [("ret_6m", True), ("ret_12m", True), ("dist_sma200", True)],
    "dividend": [("div_yield", True), ("payout", False)],
    "lowvol": [("volatility", False), ("max_drawdown", True)],
}

INFO_FIELDS = {
    "shortName": "name", "sector": "sector", "marketCap": "mcap",
    "trailingPE": "pe", "priceToBook": "pb", "enterpriseToEbitda": "ev_ebitda",
    "returnOnEquity": "roe", "profitMargins": "profit_margin", "debtToEquity": "de",
    "revenueGrowth": "rev_growth", "earningsGrowth": "eps_growth",
    "dividendYield": "div_yield", "payoutRatio": "payout",
}


# ---------------------------------------------------------------- ดึงข้อมูล
def _fetch_info(sym: str) -> dict | None:
    try:
        info = yf.Ticker(f"{sym}.BK").info or {}
    except Exception:
        return None
    if not info.get("marketCap"):
        return None
    row = {"symbol": sym}
    for k, v in INFO_FIELDS.items():
        row[v] = info.get(k)
    # Yahoo ใส่ชื่อแบบ "SPRC_STAR PETROLEUM" -> ตัดรหัสหุ้นด้านหน้าออก
    if row["name"] and row["name"].startswith(sym + "_"):
        row["name"] = row["name"][len(sym) + 1:]
    return row


def fetch_fundamentals(symbols: list[str], refresh: bool) -> pd.DataFrame:
    CACHE_DIR.mkdir(exist_ok=True)
    cache = CACHE_DIR / f"fundamentals_{dt.date.today()}.json"
    data = {}
    if cache.exists() and not refresh:
        data = json.loads(cache.read_text())
    missing = [s for s in symbols if s not in data]
    if missing:
        print(f"กำลังดึงข้อมูลพื้นฐาน {len(missing)} หุ้น ...", file=sys.stderr)
        with ThreadPoolExecutor(max_workers=8) as ex:
            for sym, row in zip(missing, ex.map(_fetch_info, missing)):
                data[sym] = row
        cache.write_text(json.dumps(data, ensure_ascii=False))
    rows = [data[s] for s in symbols if data.get(s)]
    skipped = [s for s in symbols if not data.get(s)]
    if skipped:
        print(f"ข้าม (ไม่มีข้อมูล): {', '.join(skipped)}", file=sys.stderr)
    return pd.DataFrame(rows).set_index("symbol")


def fetch_prices(symbols: list[str], refresh: bool) -> pd.DataFrame:
    CACHE_DIR.mkdir(exist_ok=True)
    cache = CACHE_DIR / f"prices_{dt.date.today()}.pkl"
    if cache.exists() and not refresh:
        px = pd.read_pickle(cache)
        if set(symbols) <= set(px.columns):
            return px[symbols]
    print(f"กำลังดึงราคาย้อนหลัง 13 เดือน {len(symbols)} หุ้น ...", file=sys.stderr)
    raw = yf.download([f"{s}.BK" for s in symbols], period="13mo", auto_adjust=True,
                      progress=False, group_by="column", threads=True)
    close = raw["Close"].rename(columns=lambda c: c.replace(".BK", ""))
    volume = raw["Volume"].rename(columns=lambda c: c.replace(".BK", ""))
    px = pd.concat({"close": close, "volume": volume}, axis=1)
    px.to_pickle(cache)
    return px.reindex(columns=pd.MultiIndex.from_product([["close", "volume"], symbols]))


# ---------------------------------------------------------------- ตัวชี้วัดทางเทคนิค
def _rsi(s: pd.Series, n: int = 14) -> float:
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = up / dn.replace(0, np.nan)
    return float((100 - 100 / (1 + rs)).iloc[-1])


def technicals(px: pd.DataFrame) -> pd.DataFrame:
    out = {}
    for sym in px["close"].columns:
        c = px["close"][sym].dropna()
        v = px["volume"][sym].reindex(c.index).fillna(0)
        if len(c) < 130:
            continue
        last = c.iloc[-1]

        def ret(days):
            return (last / c.iloc[-days - 1] - 1) * 100 if len(c) > days else np.nan

        sma50 = c.rolling(50).mean().iloc[-1]
        sma200 = c.rolling(200).mean().iloc[-1] if len(c) >= 200 else np.nan
        yr = c.iloc[-250:]
        out[sym] = {
            "price": last,
            "ret_1m": ret(21), "ret_3m": ret(63), "ret_6m": ret(126), "ret_12m": ret(250),
            "sma50": sma50, "sma200": sma200,
            "dist_sma200": (last / sma200 - 1) * 100 if sma200 == sma200 else np.nan,
            "rsi14": _rsi(c),
            "from_52w_high": (last / yr.max() - 1) * 100,
            "volatility": c.pct_change().iloc[-250:].std() * np.sqrt(250) * 100,
            "max_drawdown": ((yr / yr.cummax()) - 1).min() * 100,
            "turnover_mb": (c * v).iloc[-60:].mean() / 1e6,  # มูลค่าซื้อขายเฉลี่ย 60 วัน (ล้านบาท)
        }
    return pd.DataFrame(out).T


# ---------------------------------------------------------------- ให้คะแนน
def normalize(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    for col in ["roe", "profit_margin", "rev_growth", "eps_growth", "payout"]:
        df[col] = pd.to_numeric(df[col], errors="coerce") * 100  # สัดส่วน -> %
    # yfinance เวอร์ชันใหม่ให้ dividendYield เป็น % อยู่แล้ว เวอร์ชันเก่าเป็นสัดส่วน
    dy = pd.to_numeric(df["div_yield"], errors="coerce")
    if dy.dropna().median() < 0.5:
        dy = dy * 100
    df["div_yield"] = dy.fillna(0)
    df["mcap_bn"] = pd.to_numeric(df["mcap"], errors="coerce") / 1e9
    for col in ["pe", "pb", "ev_ebitda", "de"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    # PE/PB/EV ติดลบ = ขาดทุน/ส่วนผู้ถือหุ้นติดลบ -> ไม่ได้คะแนนด้าน value
    for col in ["pe", "pb", "ev_ebitda"]:
        df.loc[df[col] <= 0, col] = np.nan
    return df


def factor_scores(df: pd.DataFrame) -> pd.DataFrame:
    """เปอร์เซ็นไทล์ 0-100 เทียบกันภายในกลุ่ม; ค่าที่หายไปได้ 50 (กลาง ๆ)"""
    scores = pd.DataFrame(index=df.index)
    for fac, cols in FACTORS.items():
        parts = []
        for col, higher_better in cols:
            s = df[col].astype(float)
            # ตัดค่าสุดโต่ง เพื่อไม่ให้ข้อมูลผิดปกติครอบงำ
            s = s.clip(s.quantile(.02), s.quantile(.98))
            r = s.rank(pct=True, ascending=higher_better) * 100
            parts.append(r)
        scores[fac] = pd.concat(parts, axis=1).mean(axis=1).fillna(50)
    return scores.round(1)


def apply_filters(df: pd.DataFrame, f: dict) -> pd.DataFrame:
    m = pd.Series(True, index=df.index)
    if f.get("pe_positive"):
        m &= df["pe"].notna()
    if "max_pe" in f:
        m &= df["pe"] <= f["max_pe"]
    if "max_pb" in f:
        m &= df["pb"] <= f["max_pb"]
    if "min_roe" in f:
        m &= df["roe"] >= f["min_roe"]
    if "max_de" in f:
        m &= df["de"].fillna(0) <= f["max_de"]
    if "min_yield" in f:
        m &= df["div_yield"] >= f["min_yield"]
    if "max_payout" in f:
        m &= df["payout"].fillna(0) <= f["max_payout"]
    if "min_rev_growth" in f:
        m &= df["rev_growth"] >= f["min_rev_growth"]
    if f.get("above_sma200"):
        m &= df["price"] > df["sma200"]
    if "min_turnover" in f:
        m &= df["turnover_mb"] >= f["min_turnover"]
    if "min_mcap" in f:
        m &= df["mcap_bn"] >= f["min_mcap"]
    return df[m]


def signal(row) -> str:
    """สรุปภาพทางเทคนิคแบบง่าย (ไม่ใช่สัญญาณซื้อขาย)"""
    if row.price > row.sma50 > row.sma200:
        trend = "ขาขึ้น"
    elif row.price < row.sma50 < row.sma200:
        trend = "ขาลง"
    else:
        trend = "ไซด์เวย์"
    if row.rsi14 >= 70:
        trend += " · RSI สูง"
    elif row.rsi14 <= 30:
        trend += " · RSI ต่ำ"
    return trend


def run(args):
    if args.tickers_file:
        symbols = [l.strip().upper().replace(".BK", "") for l in Path(args.tickers_file).read_text().splitlines()
                   if l.strip() and not l.startswith("#")]
    else:
        symbols = UNIVERSES[args.universe]
    symbols = list(dict.fromkeys(symbols))

    fund = normalize(fetch_fundamentals(symbols, args.refresh))
    tech = technicals(fetch_prices(list(fund.index), args.refresh))
    df = fund.join(tech, how="inner")
    for c in tech.columns:
        df[c] = pd.to_numeric(df[c], errors="coerce")

    strat = STRATEGIES[args.strategy]
    filters = dict(strat["filters"])
    filters["min_turnover"] = args.min_turnover
    filters["min_mcap"] = args.min_mcap
    for k in ["max_pe", "max_pb", "min_roe", "min_yield", "max_de"]:
        if getattr(args, k) is not None:
            filters[k] = getattr(args, k)

    # คำนวณคะแนนเทียบกับทั้งกลุ่ม (ก่อนกรอง) เพื่อให้เปอร์เซ็นไทล์มีความหมาย
    scores = factor_scores(df)
    df = df.join(scores.add_prefix("s_"))
    w = strat["weights"]
    df["score"] = sum(df[f"s_{k}"] * v for k, v in w.items()).round(1)
    df["trend"] = df.apply(signal, axis=1)

    passed = apply_filters(df, filters).sort_values("score", ascending=False)
    passed.insert(0, "rank", range(1, len(passed) + 1))
    print(f"ผ่านเกณฑ์ {len(passed)} จาก {len(df)} หุ้น", file=sys.stderr)
    return passed, df, filters


COLS_SHOW = ["rank", "symbol", "name", "sector", "price", "score", "pe", "pb", "roe", "de", "div_yield",
             "rev_growth", "ret_6m", "rsi14", "trend"]


def main():
    p = argparse.ArgumentParser(description="ระบบคัดกรองหุ้นไทย")
    p.add_argument("--universe", choices=list(UNIVERSES), default="SET100")
    p.add_argument("--tickers-file", help="ไฟล์รายชื่อหุ้นของคุณเอง (บรรทัดละตัว)")
    p.add_argument("--strategy", choices=list(STRATEGIES), default="balanced")
    p.add_argument("--top", type=int, default=20)
    p.add_argument("--min-turnover", type=float, default=20, help="มูลค่าซื้อขายเฉลี่ยขั้นต่ำ (ล้านบาท/วัน)")
    p.add_argument("--min-mcap", type=float, default=5, help="มาร์เก็ตแคปขั้นต่ำ (พันล้านบาท)")
    p.add_argument("--max-pe", type=float)
    p.add_argument("--max-pb", type=float)
    p.add_argument("--min-roe", type=float, help="%%")
    p.add_argument("--min-yield", type=float, help="%%")
    p.add_argument("--max-de", type=float, help="D/E แบบ %% (100 = 1 เท่า)")
    p.add_argument("--refresh", action="store_true", help="ไม่ใช้แคช ดึงข้อมูลใหม่")
    args = p.parse_args()

    passed, full, filters = run(args)
    OUT_DIR.mkdir(exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M")
    stem = OUT_DIR / f"{args.strategy}_{args.universe if not args.tickers_file else 'custom'}_{stamp}"
    passed.to_csv(f"{stem}.csv", encoding="utf-8-sig")
    write_html(passed, full, f"{stem}.html", STRATEGIES[args.strategy], args.strategy, filters, args.top)

    with pd.option_context("display.width", 200, "display.max_columns", 20,
                           "display.float_format", "{:,.1f}".format):
        show = passed.reset_index().rename(columns={"index": "symbol"})
        show["name"] = show["name"].fillna("").str.slice(0, 22)
        print(show[COLS_SHOW].head(args.top).to_string(index=False))
    print(f"\nบันทึกแล้ว: {stem}.csv และ {stem}.html")


if __name__ == "__main__":
    main()
