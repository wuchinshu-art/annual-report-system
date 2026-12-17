#!/usr/bin/env bash
# 一鍵啟動（開發用假登入）。需要 Python 3.13+。開啟 http://localhost:8000 ，用 admin 登入。
set -e
cd "$(dirname "$0")/backend"
[ -d .venv ] || { python3 -m venv .venv && .venv/bin/pip install -q -e .; }
# 舊的 .venv 補裝後來新增的套件（年報 PDF 轉範本用 pdfplumber）
.venv/bin/python -c 'import pdfplumber' 2>/dev/null || .venv/bin/python -m pip install -q pdfplumber 2>/dev/null \
  || uv pip install -q --python .venv/bin/python pdfplumber
export AUTH_DEV=${AUTH_DEV:-1} ADMIN_ACCOUNTS=${ADMIN_ACCOUNTS:-admin}
[ -f ../data/app.db ] || .venv/bin/python -m scripts.import_template ../templates/年報範本.docx ../templates/章節對照清單.xlsx --name "股東會年報（114 年版）"
exec .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}
