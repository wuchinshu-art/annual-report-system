"""ProseMirror JSON → Word。版面、字型都在範本 .docx 裡，程式只套樣式名稱。"""
import io
from datetime import datetime
from zoneinfo import ZoneInfo
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

ALIGN = {'center': WD_ALIGN_PARAGRAPH.CENTER, 'right': WD_ALIGN_PARAGRAPH.RIGHT, 'justify': WD_ALIGN_PARAGRAPH.JUSTIFY}
TABLE_STYLE = 'Table Grid'


def _style(doc, name, fallback='Normal'):
    return name if name in {s.name for s in doc.styles} else fallback


def _runs(p, nodes):
    for n in nodes or []:
        if n['type'] == 'hardBreak':
            p.add_run().add_break()
        elif n['type'] == 'text':
            run, marks = p.add_run(n['text']), {m['type'] for m in n.get('marks', [])}
            run.bold, run.italic, run.underline = ('bold' in marks) or None, ('italic' in marks) or None, ('underline' in marks) or None


def _para(doc, n, style='Normal'):
    a = n.get('attrs') or {}
    p = doc.add_paragraph(style=_style(doc, a.get('style') or style))
    if al := ALIGN.get(a.get('textAlign')):
        p.alignment = al
    _runs(p, n.get('content'))


def _table(doc, n):
    trs = n.get('content', [])
    span = lambda c, k: c.get('attrs', {}).get(k, 1) or 1
    ncols = max(sum(span(c, 'colspan') for c in tr['content']) for tr in trs)
    t = doc.add_table(rows=len(trs), cols=ncols, style=_style(doc, TABLE_STYLE, None))
    used = set()                           # 被上方 rowspan 佔用的格
    for ri, tr in enumerate(trs):
        ci = 0
        for c in tr['content']:
            while (ri, ci) in used:
                ci += 1
            cs, rs = span(c, 'colspan'), min(span(c, 'rowspan'), len(trs) - ri)
            if ci + cs > ncols:
                break
            used |= {(r, k) for r in range(ri, ri + rs) for k in range(ci, ci + cs)}
            cell = t.cell(ri, ci).merge(t.cell(ri + rs - 1, ci + cs - 1)) if cs > 1 or rs > 1 else t.cell(ri, ci)
            paras = [x for x in c.get('content', []) if x['type'] == 'paragraph'] or [{}]
            for i, x in enumerate(paras):
                p = cell.paragraphs[0] if i == 0 else cell.add_paragraph()
                p.style = _style(doc, '表格內文')
                _runs(p, x.get('content'))
                if c['type'] == 'tableHeader':
                    for r in p.runs:
                        r.bold = True
            ci += cs


def _blocks(doc, nodes, list_level=0):
    for n in nodes:
        match n['type']:
            case 'heading':
                _para(doc, n, f"Heading {min(n.get('attrs', {}).get('level', 1) + 1, 9)}")
            case 'paragraph':
                _para(doc, n)
            case 'bulletList' | 'orderedList':
                base = 'List Bullet' if n['type'] == 'bulletList' else 'List Number'
                style = base + (f' {list_level + 1}' if list_level else '')
                for li in n.get('content', []):
                    for x in li.get('content', []):
                        _blocks(doc, [x], list_level + 1) if x['type'].endswith('List') else _para(doc, x, style)
            case 'table':
                _table(doc, n)
            case 'blockquote':
                _blocks(doc, n.get('content', []))


def build(template_path, report, chapters, draft_by=None):
    doc = Document(template_path)
    body = doc.element.body
    kids = list(body.iterchildren())
    start = next((i for i, el in enumerate(kids) if el.tag == qn('w:p') and el.find(f'{qn("w:pPr")}/{qn("w:pStyle")}') is not None
                  and doc.styles.get_by_id(el.find(f'{qn("w:pPr")}/{qn("w:pStyle")}').get(qn('w:val')), 1).name == 'Heading 1'), len(kids))
    for el in kids[start:]:
        if el.tag != qn('w:sectPr'):
            body.remove(el)
    for c in chapters:
        doc.add_paragraph(c['title'], style='Heading 1')
        for s in c['sections']:
            doc.add_paragraph(s['title'], style='Heading 2')
            _blocks(doc, s['content'].get('content', []))
    cp = doc.core_properties
    cp.title, cp.subject = report['title'], f"{report['year']}"
    if draft_by:
        stamp = datetime.now(ZoneInfo('Asia/Taipei')).strftime('%Y-%m-%d %H:%M')
        doc.sections[0].header.add_paragraph(f'草稿　匯出人：{draft_by}　{stamp}')
    upd = OxmlElement('w:updateFields')
    upd.set(qn('w:val'), 'true')
    doc.settings.element.append(upd)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
