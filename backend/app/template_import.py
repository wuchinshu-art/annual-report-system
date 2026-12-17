"""年報範本 Word（標題1=章、標題2=節）＋章節對照清單 xlsx → 範本結構 JSON。

節內容轉成 ProseMirror JSON：標題3/4 → heading 2/3；「填寫說明」「表格標題」→ 帶 style 屬性的 paragraph；表格 → table。
"""
from docx import Document
from docx.oxml.ns import qn
from openpyxl import load_workbook

HEAD = {'Heading 1': 1, 'Heading 2': 2, 'Heading 3': 3, 'Heading 4': 4, '標題 1': 1, '標題 2': 2, '標題 3': 3, '標題 4': 4}
STYLED = {'填寫說明', '表格標題'}


def _text(node):
    return [{'type': 'text', 'text': t}] if (t := node.strip()) else []


def _para(text, style=None):
    n = {'type': 'paragraph', 'content': _text(text)}
    if style:
        n['attrs'] = {'style': style}
    return n


def _table(tbl):
    """Word 表格 → ProseMirror table；gridSpan → colspan，vMerge 接續格併入上方格的 rowspan。"""
    out, top = [], {}                      # top: 起始欄 → 目前直向合併的起點格
    for i, tr in enumerate(tbl.findall(qn('w:tr'))):
        cells, col = [], 0
        for tc in tr.findall(qn('w:tc')):
            pr = tc.find(qn('w:tcPr'))
            span = pr.find(qn('w:gridSpan')) if pr is not None else None
            vm = pr.find(qn('w:vMerge')) if pr is not None else None
            cs = int(span.get(qn('w:val'))) if span is not None else 1
            if vm is not None and vm.get(qn('w:val')) != 'restart' and col in top:
                top[col]['attrs']['rowspan'] += 1
            else:
                cell = {'type': 'tableHeader' if i == 0 else 'tableCell', 'attrs': {'colspan': cs, 'rowspan': 1},
                        'content': [_para(''.join(t.text or '' for t in p.iter(qn('w:t')))) for p in tc.findall(qn('w:p'))]}
                cells.append(cell)
                top[col] = cell
            col += cs
        out.append({'type': 'tableRow', 'content': cells})
    return {'type': 'table', 'content': out}


def _depts(xlsx):
    """(章, 節) → (代碼, 建議負責部門, 填寫說明)；只取 標題 1/2 列。"""
    ws = load_workbook(xlsx, read_only=True).worksheets[0]
    hdr, *data = ws.iter_rows(values_only=True)
    ix = {h: i for i, h in enumerate(hdr)}
    out = {}
    for r in data:
        if r[ix['Word 樣式']] in ('標題 1', '標題 2'):
            out[(r[ix['章']], r[ix['節']])] = (str(r[ix['代碼']]), r[ix['建議負責部門']], r[ix['填寫說明']])
    return out


def parse(docx_path, xlsx_path=None):
    doc = Document(docx_path)
    styles = {s.style_id: s.name for s in doc.styles}
    meta = _depts(xlsx_path) if xlsx_path else {}
    chapters, sec = [], None
    for el in doc.element.body.iterchildren():
        if el.tag == qn('w:tbl'):
            if sec:
                sec['content'].append(_table(el))
            continue
        if el.tag != qn('w:p'):
            continue
        sid = el.find(f'{qn("w:pPr")}/{qn("w:pStyle")}')
        style = styles.get(sid.get(qn('w:val')) if sid is not None else None, 'Normal')
        text = ''.join(t.text or '' for t in el.iter(qn('w:t')))
        lvl = HEAD.get(style)
        if lvl == 1:
            code, dept, _ = meta.get((text, None), (str(len(chapters) + 1), None, None))
            chapters.append({'title': text, 'code': code, 'dept': dept, 'guide': None, 'sections': []})
            sec = None
        elif not chapters:
            continue  # 封面、目錄
        elif lvl == 2:
            ch = chapters[-1]
            code, dept, guide = meta.get((ch['title'], text), (f"{ch['code']}.{len(ch['sections']) + 1}", ch['dept'], None))
            sec = {'code': code, 'title': text, 'dept': dept, 'guide': guide, 'kind': 'rich', 'content': []}
            ch['sections'].append(sec)
        elif sec is None:
            if style == '填寫說明' and text.strip():
                chapters[-1]['guide'] = text.strip()
        elif lvl:
            sec['content'].append({'type': 'heading', 'attrs': {'level': lvl - 1}, 'content': _text(text)})
        elif text.strip():
            if '置入位置' in text:
                sec['kind'] = 'upload'
            sec['content'].append(_para(text, style if style in STYLED else None))
    for ch in chapters:
        for s in ch['sections']:
            s['content'] = {'type': 'doc', 'content': s['content'] or [_para('')]}
    return chapters


def summary(chapters):
    secs = [s for c in chapters for s in c['sections']]
    return {'chapters': len(chapters), 'sections': len(secs),
            'tables': sum(1 for s in secs for n in s['content']['content'] if n['type'] == 'table')}
