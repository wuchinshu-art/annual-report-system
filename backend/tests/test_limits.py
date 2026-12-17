"""快取標頭、migration 前備份、年報轉範本的限制。"""
import io, sqlite3
import pytest
from docx import Document
from app import config, db, templates
from app.report_convert import Pdf, check_docx


def _pdf(pages):
    """手工產生只有空白頁的 PDF。"""
    objs = ['<< /Type /Catalog /Pages 2 0 R >>',
            f'<< /Type /Pages /Kids [{" ".join(f"{3 + i} 0 R" for i in range(pages))}] /Count {pages} >>']
    objs += ['<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] >>'] * pages
    out, offs = bytearray(b'%PDF-1.4\n'), []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f'{i} 0 obj\n{o}\nendobj\n'.encode()
    x = len(out)
    out += f'xref\n0 {len(objs) + 1}\n0000000000 65535 f \n'.encode()
    out += ''.join(f'{o:010d} 00000 n \n' for o in offs).encode()
    out += f'trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{x}\n%%EOF\n'.encode()
    return bytes(out)


def _docx():
    d = Document()
    d.add_heading('壹、公司概況', 1)
    d.add_heading('一、公司簡介', 2)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


# ── 快取 ──────────────────────────────────────────────
@pytest.mark.skipif(not (config.FRONTEND_DIST / 'index.html').exists(), reason='前端還沒 build')
def test_cache_headers(login):
    c = login('admin')
    for path in ('/', '/admin/templates'):
        assert c.get(path).headers['cache-control'] == 'no-cache'
    asset = next((config.FRONTEND_DIST / 'assets').iterdir()).name
    assert 'immutable' in c.get(f'/assets/{asset}').headers['cache-control']
    assert c.get('/api/me').headers['cache-control'] == 'no-store'


# ── 備份 ──────────────────────────────────────────────
def test_backup_keeps_latest(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'DB_PATH', tmp_path / 'app.db')
    monkeypatch.setattr(config, 'BACKUP_KEEP', 2)
    cx = sqlite3.connect(config.DB_PATH)
    cx.execute('create table t(x)')
    cx.execute('insert into t values (42)')
    cx.commit()
    made = []
    for i in range(3):
        p = db.backup(cx, f'v{i}')
        p.touch()
        made.append(p)
    left = sorted((tmp_path / 'backups').iterdir())
    assert len(left) == 2 and made[0] not in left
    assert sqlite3.connect(left[-1]).execute('select x from t').fetchone() == (42,)


# ── 轉換限制 ───────────────────────────────────────────
def test_pdf_page_limit(tmp_path):
    p = tmp_path / 'a.pdf'
    p.write_bytes(_pdf(3))
    with pytest.raises(ValueError, match='超過上限 2 頁'):
        Pdf(p, max_pages=2)
    with pytest.raises(ValueError, match='沒有文字'):      # 沒超過頁數，才輪到內容檢查
        Pdf(p, max_pages=3)


def test_docx_checks(tmp_path):
    p = tmp_path / 'a.docx'
    p.write_bytes(_docx())
    check_docx(p, 300)
    with pytest.raises(ValueError, match='超過上限'):
        check_docx(p, 0.001)
    p.write_bytes(b'PK\x03\x04 not really a zip')
    with pytest.raises(ValueError, match='不是有效的 Word'):
        check_docx(p, 300)


def _post(c, data, name='a.docx'):
    return c.post('/api/templates/convert', data={'name': '限制測試', 'report_type': 'agm'}, files={'file': (name, data)})


def test_upload_size_limit(world, monkeypatch):
    monkeypatch.setattr(config, 'MAX_UPLOAD_MB', 0)
    r = _post(world['admin'], _docx())
    assert r.status_code == 400 and r.json()['error'] == 'too_large'


def test_convert_timeout(world, monkeypatch):
    monkeypatch.setattr(config, 'CONVERT_TIMEOUT', 0.001)
    r = _post(world['admin'], _docx())
    assert r.status_code == 400 and r.json()['error'] == 'convert_timeout'


def test_one_conversion_at_a_time(world):
    assert templates.CONVERTING.acquire(blocking=False)
    try:
        r = _post(world['admin'], _docx())
        assert r.status_code == 429 and r.json()['error'] == 'busy'
    finally:
        templates.CONVERTING.release()
    assert _post(world['admin'], _docx()).status_code == 201       # 釋放後就能轉


def test_bad_files_rejected(world, monkeypatch):
    admin = world['admin']
    r = _post(admin, b'PK\x03\x04 not a zip')
    assert r.status_code == 400 and '不是有效的 Word' in r.json()['message']
    monkeypatch.setattr(config, 'MAX_PDF_PAGES', 2)
    r = _post(admin, _pdf(3), 'big.pdf')
    assert r.status_code == 400 and '超過上限 2 頁' in r.json()['message']
