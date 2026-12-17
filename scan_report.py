"""รายงาน HTML ของระบบสแกน พร้อมกราฟ SVG ของหุ้นแต่ละตัว (ไฟล์เดียว เปิดออฟไลน์ได้)"""
from __future__ import annotations

import datetime as dt
import html
import math


def _path(vals, x0, w, ymin, ymax, y0, h):
    n = len(vals)
    pts = []
    for i, v in enumerate(vals):
        if v is None or (isinstance(v, float) and math.isnan(v)):
            continue
        x = x0 + (i / max(n - 1, 1)) * w
        y = y0 + h - (v - ymin) / (ymax - ymin or 1) * h
        pts.append(f"{x:.1f},{y:.1f}")
    return "M" + " L".join(pts) if pts else ""


def _xy(i, v, n, x0, w, ymin, ymax, y0, h):
    return x0 + (i / max(n - 1, 1)) * w, y0 + h - (v - ymin) / (ymax - ymin or 1) * h


def daily_chart(close, line, mark_idx, line_lbl, bars=130):
    c = close.iloc[-bars:].tolist()
    s = line.iloc[-bars:].tolist()
    vals = [v for v in c + s if v == v]
    lo, hi = min(vals), max(vals)
    pad = (hi - lo) * .06
    lo, hi = lo - pad, hi + pad
    W, H, x0, y0, w, h = 520, 170, 8, 8, 470, 150
    out = [f"<svg viewBox='0 0 {W} {H}' class='chart'>",
           f"<path d='{_path(s, x0, w, lo, hi, y0, h)}' class='ma'/>",
           f"<path d='{_path(c, x0, w, lo, hi, y0, h)}' class='px'/>"]
    if mark_idx is not None:
        off = len(close) - len(c)
        i = mark_idx - off
        if 0 <= i < len(c):
            x, y = _xy(i, c[i], len(c), x0, w, lo, hi, y0, h)
            out.append(f"<circle cx='{x:.1f}' cy='{y:.1f}' r='4' class='mk'/>")
    out.append(f"<text x='{x0 + w + 4}' y='{y0 + 10}' class='lbl'>{hi:.2f}</text>"
               f"<text x='{x0 + w + 4}' y='{y0 + h}' class='lbl'>{lo:.2f}</text>"
               f"<text x='{x0 + 4}' y='{y0 + 12}' class='lbl'>— ราคาปิด  <tspan class='ma-t'>— {line_lbl}</tspan>"
               f"  · รายวัน {len(c)} แท่ง</text></svg>")
    return "".join(out)


def hourly_chart(div, bars=90):
    h, r = div["h"], div["rsi"]
    start = max(0, min(div["p1"] - 10, len(h) - bars))
    lows = h["Low"].iloc[start:].tolist()
    closes = h["Close"].iloc[start:].tolist()
    rs = r.iloc[start:].tolist()
    n = len(closes)
    p1, p2 = div["p1"] - start, div["p2"] - start
    lo, hi = min(lows), max(h["High"].iloc[start:])
    W, H, x0, w = 520, 230, 8, 470
    py0, ph, ry0, rh = 8, 130, 150, 70
    x1, y1 = _xy(p1, lows[p1], n, x0, w, lo, hi, py0, ph)
    x2, y2 = _xy(p2, lows[p2], n, x0, w, lo, hi, py0, ph)
    rx1, ry1 = _xy(p1, rs[p1], n, x0, w, 0, 100, ry0, rh)
    rx2, ry2 = _xy(p2, rs[p2], n, x0, w, 0, 100, ry0, rh)
    _, r30 = _xy(0, 30, n, x0, w, 0, 100, ry0, rh)
    _, r70 = _xy(0, 70, n, x0, w, 0, 100, ry0, rh)
    # เส้นแบ่งวัน
    days = [i for i in range(1, n) if h.index[start + i].date() != h.index[start + i - 1].date()]
    sep = "".join(f"<line x1='{x0 + i / (n - 1) * w:.1f}' x2='{x0 + i / (n - 1) * w:.1f}' y1='{py0}' y2='{ry0 + rh}' class='grid'/>"
                  for i in days)
    return (f"<svg viewBox='0 0 {W} {H}' class='chart'>{sep}"
            f"<path d='{_path(closes, x0, w, lo, hi, py0, ph)}' class='px'/>"
            f"<line x1='{x1:.1f}' y1='{y1:.1f}' x2='{x2:.1f}' y2='{y2:.1f}' class='dv'/>"
            f"<circle cx='{x1:.1f}' cy='{y1:.1f}' r='3.5' class='mk'/><circle cx='{x2:.1f}' cy='{y2:.1f}' r='3.5' class='mk'/>"
            f"<line x1='{x0}' x2='{x0 + w}' y1='{r30:.1f}' y2='{r30:.1f}' class='grid'/>"
            f"<line x1='{x0}' x2='{x0 + w}' y1='{r70:.1f}' y2='{r70:.1f}' class='grid'/>"
            f"<path d='{_path(rs, x0, w, 0, 100, ry0, rh)}' class='rsi'/>"
            f"<line x1='{rx1:.1f}' y1='{ry1:.1f}' x2='{rx2:.1f}' y2='{ry2:.1f}' class='dv'/>"
            f"<circle cx='{rx1:.1f}' cy='{ry1:.1f}' r='3.5' class='mk'/><circle cx='{rx2:.1f}' cy='{ry2:.1f}' r='3.5' class='mk'/>"
            f"<text x='{x0 + 4}' y='{py0 + 12}' class='lbl'>60 นาที · ราคาปิด และ Low ที่เกิด divergence</text>"
            f"<text x='{x0 + 4}' y='{ry0 + 10}' class='lbl'>RSI(14) 60 นาที</text>"
            f"<text x='{x0 + w + 4}' y='{r30 + 4:.1f}' class='lbl'>30</text><text x='{x0 + w + 4}' y='{r70 + 4:.1f}' class='lbl'>70</text>"
            f"</svg>")


def _checks(checks):
    return "<ul class='ck'>" + "".join(
        f"<li class='{'ok' if p else 'no'}'>{html.escape(n)} <b>{html.escape(str(v))}</b></li>" for n, v, p in checks) + "</ul>"


def write_scan_html(res, scans, cfg, path, n_symbols):
    sd = res["scan_date"]
    sections = []
    if "breakout" in scans:
        b = cfg["breakout"]
        cards = []
        for x in res["breakout"]:
            i = x["info"]
            cards.append(
                f"<article><header><h3>{x['symbol']}</h3><span>ปิด {i['close']:,.2f} · เบรควันที่ {i['days_since_break']} "
                f"({i['break_date']:%d/%m}) · มูลค่า {x['turnover_mb']:,.0f} ลบ./วัน</span></header>"
                f"{daily_chart(x['series']['close'], x['series']['sma'], x['series']['break_idx'], i['ma_label'])}"
                f"{_checks(x['checks'])}"
                f"<p class='mut'>{i['ma_label']} {i['ma']:,.2f} · ราคาอยู่เหนือเส้น {i['pct_above_ma']:+.1f}% · ความชันเส้น 20 วัน {i['ma_slope_20d_pct']:+.1f}% · "
                f"Volume วันเบรค {i['break_vol_x20d']:.1f} เท่าของค่าเฉลี่ย 20 วัน · "
                f"อยู่ใต้เส้น {i['below_days_before_20']}/20 วันก่อนเบรค</p></article>")
        sections.append(
            f"<section><h2>ระบบ 1 · หุ้นเพิ่งเริ่มขาขึ้น <small>{len(cards)} ตัว</small></h2>"
            f"<p class='mut'>ราคาปิดเบรค {b['ma_type'].upper()}{b['ma_len']} รายวันวันนี้ หรือเบรคมาไม่เกิน {b['max_days']} วันและยังปิดเหนือเส้น · RSI(14) &gt; {b['rsi_min']} · "
            f"MACD เป็นบวก ({b['macd_mode']}) · เรียงจากเบรคล่าสุดก่อน</p>"
            f"<div class='grid2'>{''.join(cards) or '<p>ไม่พบหุ้นที่ผ่านเงื่อนไขในวันนี้</p>'}</div></section>")
    for kind, no, title in (("macd_zero", 2, "เส้น MACD เพิ่งตัด 0 ขึ้น"),
                            ("macd_signal", 3, "MACD เพิ่งเป็นบวก (ตัด Signal ขึ้น)")):
        if kind not in scans:
            continue
        rows = "".join(
            f"<tr><td><b>{x['symbol']}</b></td><td>วันที่ {x['info']['days_since_cross']}</td>"
            f"<td>{x['info']['cross_date']:%d/%m}</td><td class='r'>{x['info']['close']:,.2f}</td>"
            f"<td class='r'>{x['info']['macd']:+.3f}</td><td class='r'>{x['info']['macd_signal']:+.3f}</td>"
            f"<td class='r'>{x['info']['rsi']:.1f}</td><td class='r'>{x['info']['pct_vs_ema200']:+.1f}%</td>"
            f"<td class='r'>{x['turnover_mb']:,.0f}</td></tr>" for x in res[kind])
        sections.append(
            f"<section><h2>ระบบ {no} · {title} <small>{len(res[kind])} ตัว</small></h2>"
            f"<p class='mut'>ภายใน {cfg['macd']['max_days']} วัน (วันที่ตัด = วันที่ 1) และยังเป็นบวกถึงวันที่สแกน · เรียงจากตัดล่าสุดก่อน</p>"
            + (f"<table class='tb'><tr><th>หุ้น</th><th>ตัดมาแล้ว</th><th>วันที่ตัด</th><th class='r'>ปิด</th><th class='r'>MACD</th>"
               f"<th class='r'>Signal</th><th class='r'>RSI</th><th class='r'>เทียบ EMA200</th><th class='r'>มูลค่า ลบ.</th></tr>{rows}</table>"
               if rows else "<p>ไม่พบหุ้นที่ผ่านเงื่อนไขในวันนี้</p>") + "</section>")
    if "range_break" in scans:
        c = cfg["range_break"]
        rows = "".join(
            f"<tr><td><b>{x['symbol']}</b></td><td class='r'>{x['info']['close']:,.2f}</td>"
            f"<td class='r'>{x['info']['box_high']:,.2f}</td><td class='r'>{x['info']['pct_above_box']:+.1f}%</td>"
            f"<td class='r'>{x['info']['box_width_pct']:.1f}%</td><td class='r'>{x['info']['pct_vs_ema200']:+.1f}%</td>"
            f"<td class='r'>{x['info']['rsi']:.1f}</td>"
            f"<td class='r'>{(x['info']['vol_x20d'] or 0):.1f}x</td><td class='r'>{x['turnover_mb']:,.0f}</td></tr>"
            for x in res["range_break"])
        sections.append(
            f"<section><h2>ระบบ 4 · เบรคกรอบบน 2 สัปดาห์ <small>{len(res['range_break'])} ตัว</small></h2>"
            f"<p class='mut'>ราคาปิดวันนี้สูงกว่า High สูงสุดของ {c['lookback']} วันทำการก่อนหน้า · ปิดเหนือ EMA{c['ma_len']} · "
            f"RSI(14) &gt; {c['rsi_min']} · เรียงจากเบรคแรงสุดก่อน</p>"
            + (f"<table class='tb'><tr><th>หุ้น</th><th class='r'>ปิด</th><th class='r'>กรอบบน</th><th class='r'>เหนือกรอบ</th>"
               f"<th class='r'>กรอบกว้าง</th><th class='r'>เทียบ EMA200</th><th class='r'>RSI</th><th class='r'>Vol เทียบ 20 วัน</th>"
               f"<th class='r'>มูลค่า ลบ.</th></tr>{rows}</table>" if rows else "<p>ไม่พบหุ้นที่ผ่านเงื่อนไขในวันนี้</p>")
            + "</section>")
    if "reversal" in scans:
        c = cfg["reversal"]
        cards = []
        for x in res["reversal"]:
            i = x["info"]
            cards.append(
                f"<article><header><h3>{x['symbol']}</h3><span>ปิด {i['close']:,.2f} ({i['chg_1d_pct']:+.1f}%) · "
                f"20 วัน {i['chg_20d_pct']:+.1f}% · มูลค่า {x['turnover_mb']:,.0f} ลบ./วัน</span></header>"
                f"{daily_chart(x['series']['close'], x['series']['sma'], len(x['series']['close']) - 1, 'SMA10', 60)}"
                f"{hourly_chart(x['div'])}{_checks(x['checks'])}</article>")
        sections.append(
            f"<section><h2>ระบบ 5 · หุ้นขาลงที่อาจกลับตัว <small>{len(cards)} ตัว</small></h2>"
            f"<p class='mut'>ขาลง (ปิด &lt; SMA{c['trend_sma']} ที่ลาดลง) · หยุดลง (ไม่ทำ Low ใหม่ หรือปิดบวก) · "
            f"ถ่างจาก SMA{c['sma_fast']} ≤ {c['max_dist']}% · RSI(14) &lt; {c['rsi_max']} · "
            f"Bullish divergence RSI 60 นาทีในวันที่สแกน · เรียงจาก RSI ต่ำสุดก่อน</p>"
            f"<div class='grid2'>{''.join(cards) or '<p>ไม่พบหุ้นที่ผ่านเงื่อนไขในวันนี้</p>'}</div></section>")

    doc = f"""<!DOCTYPE html><html lang="th"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>สแกนหุ้น {sd:%d/%m/%Y}</title>
<style>
:root{{--bg:#fafaf8;--card:#fff;--fg:#1d1d1b;--mut:#6b6b66;--line:#e4e3de;--acc:#1f5fa8;--ma:#c47a1c;--ok:#1a7f4b;--no:#b3261e;--rsi:#7a4fb5}}
@media(prefers-color-scheme:dark){{:root{{--bg:#161615;--card:#1e1e1c;--fg:#ececea;--mut:#9a9a95;--line:#2f2f2c;--acc:#7fb0ec;--ma:#e2a656;--ok:#5cc98d;--no:#f08a80;--rsi:#b79be6}}}}
body{{margin:0;font:14px/1.55 -apple-system,"Sukhumvit Set","Noto Sans Thai",sans-serif;background:var(--bg);color:var(--fg)}}
main{{max-width:1180px;margin:auto;padding:32px 24px}} h1{{font-size:24px;margin:0}} h2{{font-size:19px;margin:36px 0 4px}}
h2 small{{font-weight:400;color:var(--mut);font-size:14px;margin-left:6px}} .mut{{color:var(--mut)}}
.grid2{{display:grid;grid-template-columns:repeat(auto-fill,minmax(500px,1fr));gap:16px;margin-top:14px}}
article{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px}}
article header{{display:flex;align-items:baseline;gap:12px;flex-wrap:wrap}} h3{{margin:0;font-size:18px;color:var(--acc)}}
header span{{color:var(--mut);font-size:13px}} .chart{{width:100%;height:auto;display:block;margin:8px 0}}
.px{{fill:none;stroke:var(--acc);stroke-width:1.6}} .ma{{fill:none;stroke:var(--ma);stroke-width:1.4;stroke-dasharray:4 3}}
.rsi{{fill:none;stroke:var(--rsi);stroke-width:1.3}} .dv{{stroke:var(--ok);stroke-width:2}} .mk{{fill:var(--ok)}}
.grid{{stroke:var(--line);stroke-width:1}} .lbl{{fill:var(--mut);font-size:10px}} .ma-t{{fill:var(--ma)}}
.ck{{list-style:none;padding:0;margin:6px 0;font-size:13px}} .ck li::before{{content:"✓ ";color:var(--ok)}} .ck li.no::before{{content:"✗ ";color:var(--no)}}
.ck b{{font-weight:500;color:var(--mut)}} article p{{font-size:12.5px;margin:6px 0 0}}
.tb{{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}} .tb td,.tb th{{padding:6px 10px;border-bottom:1px solid var(--line);text-align:left}} .tb .r{{text-align:right}}
.note{{margin-top:32px;font-size:12px;color:var(--mut)}}
</style></head><body><main>
<h1>สแกนหุ้นไทย · {sd:%d/%m/%Y}</h1>
<div class="mut">สแกน {n_symbols} หุ้น · สภาพคล่อง ≥ {cfg['min_turnover']:.0f} ล้านบาท/วัน · ข้อมูล Yahoo Finance · สร้างเมื่อ {dt.datetime.now():%d/%m/%Y %H:%M}</div>
{''.join(sections)}
<p class="note">ใช้เพื่อคัดกรองเบื้องต้นและการศึกษาเท่านั้น ไม่ใช่คำแนะนำการลงทุน · ข้อมูลจาก Yahoo Finance อาจล่าช้า ~15 นาที
และค่าอินดิเคเตอร์อาจต่างจากโปรแกรมอื่นเล็กน้อยตามจำนวนข้อมูลย้อนหลังที่ใช้คำนวณ</p>
</main></body></html>"""
    path.write_text(doc, encoding="utf-8")
