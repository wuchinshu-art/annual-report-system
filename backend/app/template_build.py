"""以年報範本.docx 為底，產生新的範本 Word 檔與章節對照清單 xlsx。

scripts/build_templates.py（內部年度報告、永續報告書）與 app/pdf_import.py（由年報 PDF 產生範本）共用。
沿用年報範本的封面版型、目錄功能變數、樣式（標題 1–4、填寫說明、表格標題、表格內文）與表格格式。

章節資料格式：[(章名, 建議部門, [(節名, 建議部門, [項目…])])]，項目可以是：
- 'G:文字'           → 填寫說明段落
- 'H3:文字'／'H4:文字' → 標題 3／標題 4（節內小標）
- 'P'                → 「【請填寫】」段落
- '【…置入位置】'      → 上傳型段落（匯入後該節為上傳節）
- T(標題, 表頭, 列)    → 表格標題＋表格＋註
"""
import copy
from pathlib import Path
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from openpyxl import Workbook

TPL_DIR = Path(__file__).resolve().parents[2] / 'templates'
BASE = TPL_DIR / '年報範本.docx'
W = 9638                                   # 表格總寬（dxa），與年報範本一致
NOTE = '註：【請填寫：資料期間、單位及附註】'
# 股東會年報各章（以章名「壹」等前綴）與各節（以代碼）建議負責部門
AGM_DEPT = {
    '壹': '董事長室', '貳': '公司治理主管', '參': '財會部', '肆': '業務部', '伍': '財會部', '陸': '財會部', '附錄': '財會部',
    '1.1': '董事長室', '2.1': '股務單位', '2.2': '人資部', '2.3': '公司治理主管', '2.4': '財會部', '2.5': '財會部',
    '2.6': '股務單位', '2.7': '股務單位', '2.8': '股務單位', '2.9': '財會部', '3.1': '股務單位', '3.5': '股務單位',
    '3.6': '股務單位', '4.1': '業務部', '4.2': '業務部', '4.3': '人資部', '4.4': '環安部', '4.5': '人資部',
    '4.6': '資訊部', '4.7': '法務部', '5.6': '風險管理單位', '6.3': '公司治理主管', '6.4': '法務部', '7.1': '財會部',
}


def T(title, headers, rows=2):
    """表格：rows 為空白列數，或第一欄的列名清單。"""
    return ('T', title, headers, rows)


def set_text(p, text):
    runs = p.findall(qn('w:r'))
    for r in runs[1:]:
        p.remove(r)
    if runs:
        ts = runs[0].findall(qn('w:t'))
        for t in ts[1:]:
            runs[0].remove(t)
        if ts:
            ts[0].text = text
            ts[0].set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')


def _tc(text, width, head):
    tc = OxmlElement('w:tc')
    pr = OxmlElement('w:tcPr')
    w = OxmlElement('w:tcW')
    w.set(qn('w:type'), 'dxa')
    w.set(qn('w:w'), str(width))
    pr.append(w)
    if head:
        shd = OxmlElement('w:shd')
        shd.set(qn('w:val'), 'clear')
        shd.set(qn('w:fill'), 'D9D9D9')
        pr.append(shd)
    tc.append(pr)
    p = OxmlElement('w:p')
    ppr = OxmlElement('w:pPr')
    ps = OxmlElement('w:pStyle')
    ps.set(qn('w:val'), '表格內文')
    ppr.append(ps)
    if head:
        jc = OxmlElement('w:jc')
        jc.set(qn('w:val'), 'center')
        ppr.append(jc)
    p.append(ppr)
    if text:
        r = OxmlElement('w:r')
        t = OxmlElement('w:t')
        t.text = text
        r.append(t)
        p.append(r)
    tc.append(p)
    return tc


def _table(tblpr, headers, rows):
    n = len(headers)
    width = W // n
    tbl = OxmlElement('w:tbl')
    tbl.append(copy.deepcopy(tblpr))
    grid = OxmlElement('w:tblGrid')
    for _ in range(n):
        g = OxmlElement('w:gridCol')
        g.set(qn('w:w'), str(width))
        grid.append(g)
    tbl.append(grid)
    labels = rows if isinstance(rows, list) else [''] * rows
    for i, label in enumerate([None] + labels):
        tr = OxmlElement('w:tr')
        if i == 0:
            trpr = OxmlElement('w:trPr')
            trpr.append(OxmlElement('w:tblHeader'))
            tr.append(trpr)
        cells = headers if i == 0 else [label] + [''] * (n - 1)
        for c in cells:
            tr.append(_tc(c, width, i == 0))
        tbl.append(tr)
    return tbl


def build(chapters, out, cover=None, header=None, base=BASE):
    """cover：封面前 10 段的新文字（None＝保留年報範本封面與封面內頁）；header：頁首文字（None＝不改）。"""
    doc = Document(base)
    body = doc.element.body
    els = list(body.iterchildren())
    sect = body.find(qn('w:sectPr'))
    first_h1 = next(i for i, e in enumerate(els) if e.xpath('string(.//w:pStyle/@w:val)') == 'Heading1')
    toc_at = next(i for i, e in enumerate(els) if e.xpath('string(.)').startswith('目'))
    proto_fill = copy.deepcopy(next(e for e in els[first_h1:] if e.xpath('string(.)') == '【請填寫】'))
    tblpr = copy.deepcopy(next(e for e in els if e.tag == qn('w:tbl')).find(qn('w:tblPr')))
    for i, e in enumerate(els):            # 拿掉原本內文；有 cover 時改封面字並拿掉封面內頁表格
        if e is sect:
            continue
        if i >= first_h1:
            body.remove(e)
        elif cover is not None:
            if i < 10:
                set_text(e, cover[i] if i < len(cover) else '')
            elif i < toc_at:
                body.remove(e)
    if header is not None:
        for p in doc.sections[0].header.paragraphs[:1]:
            set_text(p._p, header)

    def add(style, text):
        doc.add_paragraph(text, style=style)

    for ch_title, _, secs in chapters:
        add('Heading 1', ch_title)
        for s_title, _, items in secs:
            add('Heading 2', s_title)
            for it in items:
                if isinstance(it, tuple):
                    _, title, headers, rows = it
                    add('表格標題', title)
                    sect.addprevious(_table(tblpr, headers, rows))
                    add('填寫說明', NOTE)
                elif it == 'P' or it.startswith('【'):
                    p = copy.deepcopy(proto_fill)
                    if it != 'P':
                        set_text(p, it)
                    sect.addprevious(p)
                elif it.startswith('G:'):
                    add('填寫說明', it[2:])
                elif it[:2] in ('H3', 'H4'):
                    add(f'Heading {it[1]}', it[3:])
    doc.save(out)


def guide_of(items):
    return next((i[2:] for i in items if isinstance(i, str) and i.startswith('G:')), None)


def mapping(chapters, out):
    """chapters: [(章, 部門, [(節, 部門, 說明)])]"""
    wb = Workbook()
    ws = wb.active
    ws.title = '章節對照'
    ws.append(['代碼', '章', '節', 'Word 樣式', '建議負責部門', '填寫說明'])
    for ci, (ch, dept, secs) in enumerate(chapters, 1):
        ws.append([str(ci), ch, None, '標題 1', dept, None])
        for si, (s, sdept, guide) in enumerate(secs, 1):
            ws.append([f'{ci}.{si}', ch, s, '標題 2', sdept, guide])
    for col, w in zip('ABCDEF', (8, 36, 60, 10, 16, 60)):
        ws.column_dimensions[col].width = w
    wb.save(out)


def mapping_from(chapters, out):
    """直接用 build() 的章節資料產生對照清單；節的填寫說明取第一個 'G:' 項目。"""
    mapping([(c, d, [(s, sd, guide_of(it)) for s, sd, it in secs]) for c, d, secs in chapters], out)
