"""สร้างรายงาน HTML ไฟล์เดียว (เปิดในเบราว์เซอร์ได้ทันที ไม่ต้องต่อเน็ต)"""
from __future__ import annotations

import datetime as dt
import html
import json
import math

FACTOR_TH = {"value": "มูลค่า", "quality": "คุณภาพ", "growth": "เติบโต",
             "momentum": "โมเมนตัม", "dividend": "ปันผล", "lowvol": "ผันผวนต่ำ"}

FILTER_TH = {
    "pe_positive": "มีกำไร (P/E > 0)", "max_pe": "P/E ≤ {}", "max_pb": "P/BV ≤ {}",
    "min_roe": "ROE ≥ {}%", "max_de": "D/E ≤ {}%", "min_yield": "ปันผล ≥ {}%",
    "max_payout": "Payout ≤ {}%", "min_rev_growth": "รายได้โต ≥ {}%",
    "above_sma200": "ราคาอยู่เหนือ SMA200", "min_turnover": "สภาพคล่อง ≥ {} ลบ./วัน",
    "min_mcap": "Market cap ≥ {} พันล้านบาท",
}

COLUMNS = [
    ("rank", "#", 0), ("symbol", "หุ้น", None), ("sector", "กลุ่ม", None), ("price", "ราคา", 2),
    ("score", "คะแนน", 1), ("pe", "P/E", 1), ("pb", "P/BV", 2), ("roe", "ROE %", 1),
    ("de", "D/E %", 0), ("div_yield", "ปันผล %", 2), ("rev_growth", "รายได้โต %", 1),
    ("ret_6m", "6 เดือน %", 1), ("ret_12m", "12 เดือน %", 1), ("rsi14", "RSI", 0),
    ("turnover_mb", "มูลค่าซื้อขาย ลบ.", 0), ("trend", "แนวโน้ม", None),
]


def _fmt(v, d):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "–"
    if d is None:
        return html.escape(str(v))
    return f"{v:,.{d}f}"


def write_html(passed, full, path, strat, strat_key, filters, top):
    rows = []
    weights = strat["weights"]
    for sym, r in passed.iterrows():
        cells = []
        for col, _, d in COLUMNS:
            v = sym if col == "symbol" else r.get(col)
            sort = "" if d is None or v is None or (isinstance(v, float) and math.isnan(v)) else f' data-v="{v}"'
            cls = ""
            if col in ("ret_6m", "ret_12m", "rev_growth") and isinstance(v, float) and not math.isnan(v):
                cls = " class='pos'" if v > 0 else " class='neg'"
            if col == "symbol":
                cells.append(f"<td class='sym' title='{html.escape(str(r.get('name') or ''))}'>{sym}</td>")
            elif col == "score":
                bars = "".join(
                    f"<span title='{FACTOR_TH[k]} {r[f's_{k}']:.0f}' style='height:{max(r[f's_{k}'], 4) / 100 * 18:.0f}px'></span>"
                    for k in FACTOR_TH)
                cells.append(f"<td{sort}><b>{v:.1f}</b><span class='bars'>{bars}</span></td>")
            else:
                cells.append(f"<td{sort}{cls}>{_fmt(v, d)}</td>")
        hidden = " class='more'" if len(rows) >= top else ""
        rows.append(f"<tr{hidden}>{''.join(cells)}</tr>")

    fl = " · ".join(FILTER_TH[k].format(v) for k, v in filters.items() if k in FILTER_TH and v not in (None, False))
    wl = " · ".join(f"{FACTOR_TH[k]} {v * 100:.0f}%" for k, v in weights.items())
    head = "".join(f"<th data-i='{i}'>{t}</th>" for i, (_, t, _) in enumerate(COLUMNS))
    sectors = passed["sector"].fillna("ไม่ระบุ").value_counts().head(6)
    sector_html = "".join(f"<li>{html.escape(s)} <b>{n}</b></li>" for s, n in sectors.items())

    doc = f"""<!DOCTYPE html><html lang="th"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>คัดกรองหุ้นไทย · {html.escape(strat['label'])}</title>
<style>
:root{{--bg:#fafaf8;--fg:#1d1d1b;--mut:#6b6b66;--line:#e4e3de;--acc:#1f5fa8;--pos:#1a7f4b;--neg:#b3261e}}
@media(prefers-color-scheme:dark){{:root{{--bg:#161615;--fg:#ececea;--mut:#9a9a95;--line:#2c2c2a;--acc:#7fb0ec;--pos:#5cc98d;--neg:#f08a80}}}}
body{{margin:0;font:14px/1.5 -apple-system,"Sukhumvit Set","Noto Sans Thai",sans-serif;background:var(--bg);color:var(--fg)}}
main{{max-width:1280px;margin:auto;padding:32px 24px}}
h1{{font-size:24px;margin:0 0 4px}} .mut{{color:var(--mut)}}
.meta{{display:flex;gap:32px;flex-wrap:wrap;margin:20px 0;padding:16px 0;border-block:1px solid var(--line)}}
.meta div>b{{display:block;font-size:22px}} .meta ul{{margin:0;padding:0;list-style:none;columns:2;column-gap:20px}}
.wrap{{overflow-x:auto}} table{{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}}
th,td{{padding:7px 10px;text-align:right;white-space:nowrap;border-bottom:1px solid var(--line)}}
th{{position:sticky;top:0;background:var(--bg);cursor:pointer;font-weight:600;color:var(--mut);user-select:none}}
th:hover{{color:var(--fg)}} td:nth-child(2),td:nth-child(3),td:last-child,th:nth-child(2),th:nth-child(3),th:last-child{{text-align:left}}
td.sym{{font-weight:600;color:var(--acc)}} .pos{{color:var(--pos)}} .neg{{color:var(--neg)}}
.bars{{display:inline-flex;gap:2px;align-items:flex-end;height:18px;margin-left:8px;vertical-align:-3px}}
.bars span{{width:4px;background:var(--acc);opacity:.75;border-radius:1px}}
tr.more{{display:none}} body.all tr.more{{display:table-row}}
button{{margin-top:12px;font:inherit;padding:6px 14px;border:1px solid var(--line);background:none;color:var(--fg);border-radius:6px;cursor:pointer}}
.note{{margin-top:28px;font-size:12px;color:var(--mut);max-width:80ch}}
</style></head><body><main>
<h1>{html.escape(strat['label'])}</h1>
<div class="mut">ข้อมูล ณ {dt.datetime.now():%d/%m/%Y %H:%M} · แหล่งข้อมูล Yahoo Finance</div>
<div class="meta">
 <div><span class="mut">ผ่านเกณฑ์</span><b>{len(passed)} / {len(full)}</b></div>
 <div style="max-width:420px"><span class="mut">น้ำหนักปัจจัย</span><br>{wl}</div>
 <div style="max-width:420px"><span class="mut">เงื่อนไขขั้นต่ำ</span><br>{fl}</div>
 <div><span class="mut">กลุ่มอุตสาหกรรมที่พบมาก</span><ul>{sector_html}</ul></div>
</div>
<p class="mut">แท่งเล็กข้างคะแนน = คะแนนรายปัจจัย ({' · '.join(FACTOR_TH.values())}) · คลิกหัวคอลัมน์เพื่อเรียง</p>
<div class="wrap"><table><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table></div>
{"<button onclick=\"document.body.classList.toggle('all');this.textContent=document.body.classList.contains('all')?'แสดงเฉพาะ Top':'แสดงทั้งหมด'\">แสดงทั้งหมด</button>" if len(passed) > top else ""}
<p class="note">คะแนนเป็นเปอร์เซ็นไทล์ (0–100) เทียบกันภายในกลุ่มหุ้นที่คัดกรอง ไม่ใช่คะแนนสัมบูรณ์ ·
ข้อมูลงบการเงินจาก Yahoo Finance อาจล่าช้าหรือคลาดเคลื่อน ควรตรวจสอบกับ SET / SETSMART / งบการเงินของบริษัทก่อนตัดสินใจ ·
เครื่องมือนี้ใช้เพื่อการศึกษาและคัดกรองเบื้องต้นเท่านั้น ไม่ใช่คำแนะนำการลงทุน</p>
</main>
<script>
document.querySelectorAll('th').forEach(th=>th.onclick=()=>{{
 const i=+th.dataset.i,tb=document.querySelector('tbody'),asc=th.dataset.asc!=='1';
 document.querySelectorAll('th').forEach(h=>delete h.dataset.asc);th.dataset.asc=asc?'1':'0';
 const rs=[...tb.rows].sort((a,b)=>{{const x=a.cells[i],y=b.cells[i];
  if(x.dataset.v!==undefined||y.dataset.v!==undefined){{const p=x.dataset.v===undefined?-Infinity:+x.dataset.v,q=y.dataset.v===undefined?-Infinity:+y.dataset.v;return asc?p-q:q-p}}
  return asc?x.textContent.localeCompare(y.textContent,'th'):y.textContent.localeCompare(x.textContent,'th')}});
 document.body.classList.add('all');rs.forEach(r=>tb.appendChild(r))}});
</script></body></html>"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(doc)
