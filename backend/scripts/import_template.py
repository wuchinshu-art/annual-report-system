"""把年報範本 Word（＋章節對照清單 xlsx）匯入成系統範本。

用法：python -m scripts.import_template 年報範本.docx [章節對照清單.xlsx] --name "股東會年報（114 年版）" --type agm
"""
import argparse
from pathlib import Path
from app.db import migrate, tx
from app.templates import import_template

ap = argparse.ArgumentParser()
ap.add_argument('docx', type=Path)
ap.add_argument('xlsx', type=Path, nargs='?')
ap.add_argument('--name', default='股東會年報範本')
ap.add_argument('--type', default='agm', help='報告類型代碼（admin 在「範本」頁維護；預設 agm）')
a = ap.parse_args()
migrate()
with tx() as cx:
    tid = import_template(cx, a.docx, a.xlsx, a.name, a.type, 'system')
print(f'已匯入範本 id={tid}')
