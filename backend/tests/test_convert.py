"""年報（PDF／Word）轉範本。"""
import io, os
from pathlib import Path
import pytest
from docx import Document
from app.report_convert import Line, _group, _vchar, assemble, convert, parse_toc, table_spec

SAMPLE_PDF = os.environ.get('SAMPLE_REPORT_PDF')     # 選用：真實年報 PDF 的路徑


def _report_docx(path, styled=False):
    """模擬一份去年已完成的年報 Word：styled＝用標題樣式；否則只靠粗體＋編號。"""
    d = Document()

    def h(text, lvl):
        if styled:
            d.add_heading(text, lvl)
        else:
            d.add_paragraph().add_run(text).bold = True

    d.add_paragraph('目錄')
    d.add_paragraph('壹、致股東報告書\t1')
    h('壹、致股東報告書', 1)
    d.add_paragraph('各位股東：本公司今年營收新台幣 40.37 億元。')
    d.add_paragraph('一、本段不是節，只是致股東報告書裡的編號段落。')
    h('貳、營運概況', 1)
    h('一、業務內容', 2)
    d.add_paragraph('（一）業務範圍')
    d.add_paragraph('本公司主要經營記憶體 IC 設計。')
    d.add_paragraph('1.主要產品之營業比重')
    d.add_paragraph('單位：新台幣仟元')
    t = d.add_table(rows=3, cols=3)
    for r, vals in enumerate((('年度\n項目', '113 年度', '114 年度'), ('營業收入', '3,480,000', '4,037,000'),
                              ('營業毛利', '512,000', '700,000'))):
        for c, v in enumerate(vals):
            t.cell(r, c).text = v
    d.add_paragraph('（二）重大訴訟：無此情形。')
    h('二、員工資料', 2)
    t = d.add_table(rows=2, cols=3)
    for c, v in enumerate(('職稱', '姓名', '到職日')):
        t.cell(0, c).text = v
    for c, v in enumerate(('經理', '王小明', '2020/1/1')):
        t.cell(1, c).text = v
    d.save(path)


def _flat(chapters):
    return {s: items for _, _, ss in chapters for s, _, items in ss}


@pytest.mark.parametrize('styled', [True, False])
def test_word_report_to_template(tmp_path, styled):
    src, out, xl = tmp_path / 'ar.docx', tmp_path / 'tpl.docx', tmp_path / 'map.xlsx'
    _report_docx(src, styled)
    st = convert(src, out, xl)
    assert st['source'] == 'docx' and st['chapters'] == 2 and st['sections'] == 3 and st['tables'] == 2
    from app.template_import import parse
    chs = parse(out, xl)
    assert [c['title'] for c in chs] == ['壹、致股東報告書', '貳、營運概況']
    assert [s['title'] for s in chs[0]['sections']] == ['致股東報告書']        # 沒有節的章：整章一節
    assert [s['title'] for s in chs[1]['sections']] == ['一、業務內容', '二、員工資料']
    text = out.read_bytes()
    doc = Document(io.BytesIO(text))
    body = '\n'.join(p.text for p in doc.paragraphs)
    cells = [c.text for t in doc.tables for r in t.rows for c in r.cells]
    assert '（一）業務範圍' in body and '1.主要產品之營業比重' in body and '去年填寫：無此情形。' in body
    assert '去年單位：新台幣仟元' in body
    assert '營業收入' in cells and '113 年度' in cells and '年度／項目' in cells   # 財務表留列名
    assert not any(x in body + ''.join(cells) for x in ('40.37', '4,037,000', '王小明', '記憶體 IC 設計'))


def test_table_spec():
    assert table_spec([['年度\n項目', '113年', '114年'], ['營業收入', '1', '2'], ['淨利', '3', '4']]) == \
        (['年度／項目', '113年', '114年'], ['營業收入', '淨利'])
    # 兩層表頭
    assert table_spec([['職稱', '113 年度', '', '114 年度', ''], ['', '本公司', '合併', '本公司', '合併'], ['董事', '1', '2', '3', '4']]) == \
        (['職稱', '113 年度 本公司', '113 年度 合併', '114 年度 本公司', '114 年度 合併'], 3)
    # 左欄標題、右欄內容的表
    assert table_spec([['公 司 債 種 類', '', '第三次無擔保轉換公司債'], ['發 行 日 期', '', '111年5月24日'], ['面 額', '', '十萬元']]) == \
        (['項目', '內容'], ['公司債種類', '發行日期', '面額'])
    # 一般表格不抄資料列
    assert table_spec([['姓名', '職稱'], ['王小明', '經理'], ['李大華', '協理']]) == (['姓名', '職稱'], 3)
    assert table_spec([['只有一欄'], ['x']]) is None


class _FakePdf:
    def __init__(self, pages):
        self.pages = pages
        self.lines = [[Line(i, {'top': k * 20, 'bottom': k * 20 + 12, 'x0': x0, 'x1': 500, 'text': t,
                                'chars': [{'size': 12}]}) for k, (t, x0) in enumerate(p)] for i, p in enumerate(pages)]


def test_toc_with_wrapped_entries():
    doc = _FakePdf([[('封面', 200)], [
        ('目 錄', 260),
        ('壹、致股東報告書 ........................ 1', 64),
        ('貳、公司治理 ........................ 4', 64),
        ('一、董事、總經理、副總經理、協理、各部門及分支機構主管資料 ......... 4', 87),
        ('六、公司之董事長、總經理、負責財務或會計事務之經理人，最近一年內曾任職於簽', 87),
        ('證會計師所屬事務所或其關係企業之情形 .................... 43', 111),
        ('五、轉投資政策及未來一年投資計畫 70', 87),
        ('附錄 ........ 80', 64),
    ]])
    pages, entries = parse_toc(doc)
    assert pages == {1}
    assert [(e['level'], e['page']) for e in entries] == [(1, 1), (1, 4), (2, 4), (2, 43), (2, 70), (1, 80)]
    assert entries[3]['title'] == '六、公司之董事長、總經理、負責財務或會計事務之經理人，最近一年內曾任職於簽證會計師所屬事務所或其關係企業之情形'


def test_assemble_page_guides():
    chs = assemble([('page', 1, False), ('h1', '壹、公司治理'), ('h2', '一、董事資料'), ('page', 2, True),
                    ('page', 3, False), ('line', '（一）董事會運作情形', True), ('h2', '二、會計師公費')])
    items = chs[0][1][0][1]
    assert items == ['G:參考去年年報第 1–3 頁。', 'H3:（一）董事會運作情形', 'P']


def test_rotated_text_is_read_upright():
    # 橫式頁：字由下往上排（matrix b>0），下一行在右邊；轉正後應讀成「職稱」「姓名」兩行
    H, W = 842, 595
    def ch(text, x0, top):
        return {'x0': x0, 'x1': x0 + 10, 'top': top, 'bottom': top + 10, 'text': text, 'size': 10}
    chars = [ch('職', 100, 500), ch('稱', 100, 490), ch('姓', 115, 500), ch('名', 115, 490)]
    lines = _group([(*_vchar(c, 1, W, H), c['text'], c['size']) for c in chars])
    assert [l[3] for l in lines] == ['職稱', '姓名']


def test_multi_level_header():
    data = [['職稱', '姓名', '董事酬金', '', '', '', '領取酬金'],
            ['', '', '報酬 A', '', '退職退休金 B', '', ''],
            ['', '', '本公司', '所有公司', '本公司', '所有公司', ''],
            ['董事長', '王大明', '1,000', '1,000', '0', '0', '無']]
    assert table_spec(data) == (['職稱', '姓名', '董事酬金 報酬 A 本公司', '董事酬金 報酬 A 所有公司',
                                 '董事酬金 退職退休金 B 本公司', '董事酬金 退職退休金 B 所有公司', '領取酬金'], 3)


@pytest.mark.skipif(not SAMPLE_PDF, reason='設定 SAMPLE_REPORT_PDF 才跑真實年報 PDF')
def test_real_pdf(tmp_path):
    st = convert(Path(SAMPLE_PDF), tmp_path / 'tpl.docx', tmp_path / 'map.xlsx')
    assert st['toc'] and st['chapters'] >= 5 and st['sections'] >= 20 and not st['missing']


def test_convert_api(world, raw, tmp_path):
    src = tmp_path / 'ar.docx'
    _report_docx(src)
    admin = world['admin']
    with src.open('rb') as f:
        assert world['alice'].post('/api/templates/convert', data={'name': 'x'}, files={'file': ('ar.docx', f)}).status_code == 403
    assert admin.post('/api/templates/convert', data={'name': 'x'}, files={'file': ('ar.txt', b'hello')}).status_code == 400
    assert admin.post('/api/templates/convert', data={'name': 'x'}, files={'file': ('ar.pdf', b'not a pdf')}).status_code == 400
    with src.open('rb') as f:
        r = admin.post('/api/templates/convert', data={'name': '去年年報轉換', 'report_type': 'agm'}, files={'file': ('ar.docx', f)})
    assert r.status_code == 201, r.text
    t = r.json()
    assert t['counts'] == {'chapters': 2, 'sections': 3, 'tables': 2} and t['convert']['source'] == 'docx'
    assert raw().execute("select count(*) from audit_log where action='template_convert'").fetchone()[0] == 1
    d = admin.get(f'/api/templates/{t["id"]}/template.docx')
    assert d.status_code == 200 and d.content[:2] == b'PK'
    assert world['alice'].get(f'/api/templates/{t["id"]}/template.docx').status_code == 403
    # 轉出來的範本可以直接開報告
    r = world['alice'].post('/api/reports', json={'template_id': t['id'], 'year': 2027})
    assert r.status_code == 201, r.text
