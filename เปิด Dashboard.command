#!/bin/bash
# ดับเบิลคลิกไฟล์นี้เพื่อเปิด Dashboard สแกนหุ้น (ปิดหน้าต่าง Terminal = ปิด Dashboard)
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt
fi
caffeinate -i .venv/bin/python dashboard.py
