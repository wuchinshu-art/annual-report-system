"""把去年的年報（PDF 或 Word）轉成範本 Word ＋ 章節對照清單 xlsx，可選擇直接匯入系統。

用法（在 backend/ 下執行）：
  python -m scripts.convert_report 114年年報.pdf                       # 產生 114年年報範本.docx、114年年報章節對照清單.xlsx
  python -m scripts.convert_report 114年年報.pdf -o ../templates/新範本.docx
  python -m scripts.convert_report 114年年報.docx --import --name "股東會年報（115 年版）" --type agm
"""
import argparse, json
from pathlib import Path
from app.report_convert import convert

ap = argparse.ArgumentParser()
ap.add_argument('source', type=Path, help='年報 .pdf 或 .docx')
ap.add_argument('-o', '--out', type=Path, help='輸出的範本 .docx（預設與來源同資料夾）')
ap.add_argument('--import', dest='do_import', action='store_true', help='轉完直接匯入系統')
ap.add_argument('--name', help='匯入時的範本名稱（預設用檔名）')
ap.add_argument('--type', default='agm', help='報告類型代碼（admin 在「範本」頁維護；預設 agm）')
a = ap.parse_args()
out = a.out or a.source.with_name(f'{a.source.stem}範本.docx')
xlsx = out.with_name(out.stem.removesuffix('範本') + '章節對照清單.xlsx')
st = convert(a.source, out, xlsx)
print(json.dumps(st, ensure_ascii=False, indent=1))
print(f'已產生 {out}\n已產生 {xlsx}')
if st['missing']:
    print('目錄裡有、但內文找不到的章節：', '、'.join(st['missing']))
if a.do_import:
    from app.db import migrate, tx
    from app.templates import import_template
    migrate()
    with tx() as cx:
        tid = import_template(cx, out, xlsx, a.name or a.source.stem, a.type, 'system')
    print(f'已匯入範本 id={tid}')
