"""ProseMirror JSON → Word。版面、字型都在範本 .docx 裡，程式只套樣式名稱。"""
import io
from datetime import datetime
from zoneinfo import ZoneInfo
import re
from docx import Document
from docx.image.image import Image
from docx.opc.packuri import PackURI
from docx.opc.part import Part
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


def _table(doc, n, images=None):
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
            first = [True]

            def para(first=first):
                p = cell.paragraphs[0] if first[0] else cell.add_paragraph()
                first[0] = False
                p.style = _style(doc, '表格內文')
                return p
            _cell(para, c.get('content', []), images, _usable(doc) * cs // ncols, c['type'] == 'tableHeader')
            if first[0]:
                para()
            ci += cs


def _cell(para, nodes, images, width, header, bullet=''):
    """儲存格裡的內容：段落、標題、清單（加項目符號）、圖片（不超過欄寬）。"""
    for x in nodes:
        t = x.get('type')
        if t in ('paragraph', 'heading'):
            p = para()
            if bullet:
                p.add_run(bullet)
            _runs(p, x.get('content'))
            if header or t == 'heading':
                for r in p.runs:
                    r.bold = True
        elif t == 'image':
            p = para()
            if not _picture(p, x, images, width):
                p.add_run('［圖片無法匯出］')
        elif t in ('bulletList', 'orderedList'):
            for i, li in enumerate(x.get('content', []), 1):
                _cell(para, li.get('content', []), images, width, header, '• ' if t == 'bulletList' else f'{i}. ')
        elif x.get('content'):
            _cell(para, x['content'], images, width, header, bullet)


IMAGE_SRC = re.compile(r'/images/([0-9a-f]{64})$')


def _usable(doc):
    sec = doc.sections[-1]
    return sec.page_width - sec.left_margin - sec.right_margin


def _picture(p, n, images, width):
    """在段落 p 放圖（置中、寬度不超過 width；原圖較小就用原尺寸）。只放這份報告上傳過的圖；放不了回 False。"""
    m = IMAGE_SRC.search((n.get('attrs') or {}).get('src') or '')
    path = m and (images or {}).get(m[1])
    if not (path and path.is_file()):
        return False
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.add_run().add_picture(str(path), width=min(Image.from_file(str(path)).width, width))
    return True


def _image(doc, n, images):
    p = doc.add_paragraph()
    if not _picture(p, n, images, _usable(doc)):
        p.add_run('［圖片無法匯出］')


def _blocks(doc, nodes, list_level=0, images=None):
    for n in nodes:
        match n['type']:
            case 'image':
                _image(doc, n, images or {})
            case 'heading':
                _para(doc, n, f"Heading {min(n.get('attrs', {}).get('level', 1) + 1, 9)}")
            case 'paragraph':
                _para(doc, n)
            case 'bulletList' | 'orderedList':
                base = 'List Bullet' if n['type'] == 'bulletList' else 'List Number'
                style = base + (f' {list_level + 1}' if list_level else '')
                for li in n.get('content', []):
                    for x in li.get('content', []):
                        if x['type'].endswith('List'):
                            _blocks(doc, [x], list_level + 1, images)
                        elif x['type'] == 'image':
                            _image(doc, x, images)
                        else:
                            _para(doc, x, style)
            case 'table':
                _table(doc, n, images)
            case 'blockquote':
                _blocks(doc, n.get('content', []), images=images)


AF_CHUNK = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/aFChunk'
DOCX_MAIN = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml'


def _embed(doc, path, n):
    """上傳的 Word 原樣嵌入（altChunk）：Word 開檔時把整份內容併進來，格式、圖片、頁面方向都保留。"""
    part = Part(PackURI(f'/word/upload{n}.docx'), DOCX_MAIN, path.read_bytes(), doc.part.package)
    chunk = OxmlElement('w:altChunk')
    chunk.set(qn('r:id'), doc.part.relate_to(part, AF_CHUNK))
    body = doc.element.body
    body.insert(len(body) - 1 if body[-1].tag == qn('w:sectPr') else len(body), chunk)


def build(template_path, report, chapters, draft_by=None, images=None):
    """images：{sha256: 檔案路徑}，這份報告各節上傳過的圖片。"""
    doc = Document(template_path)
    body = doc.element.body
    kids = list(body.iterchildren())
    start = next((i for i, el in enumerate(kids) if el.tag == qn('w:p') and el.find(f'{qn("w:pPr")}/{qn("w:pStyle")}') is not None
                  and doc.styles.get_by_id(el.find(f'{qn("w:pPr")}/{qn("w:pStyle")}').get(qn('w:val')), 1).name == 'Heading 1'), len(kids))
    for el in kids[start:]:
        if el.tag != qn('w:sectPr'):
            body.remove(el)
    n = 0
    for c in chapters:
        doc.add_paragraph(c['title'], style='Heading 1')
        for s in c['sections']:
            doc.add_paragraph(s['title'], style='Heading 2')
            if s.get('file') and s['file'].is_file():
                n += 1
                _embed(doc, s['file'], n)
            else:
                _blocks(doc, s['content'].get('content', []), images=images)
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
