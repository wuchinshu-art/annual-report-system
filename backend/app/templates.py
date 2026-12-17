import hashlib, shutil, tempfile, threading
from pathlib import Path
from urllib.parse import quote
from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from . import config
from .audit import log
from .auth import current_user
from .db import connect, jd, jl, row, rows, tx
from .errors import err, need
from .perm import can
from .report_convert import ConvertTimeout, convert_isolated
from .report_types import names, require_active
from .template_import import parse, summary

r = APIRouter()


def import_template(cx, docx: Path, xlsx: Path | None, name, report_type, actor):
    require_active(cx, report_type)
    try:
        chapters = parse(docx, xlsx)
    except Exception as e:
        raise err(400, 'bad_template', f'範本檔讀不到：{e}')
    if not any(c['sections'] for c in chapters):
        raise err(400, 'bad_template', '範本裡找不到「標題 1」章與「標題 2」節')
    data = docx.read_bytes()
    dest = config.DATA_DIR / 'templates' / f'{hashlib.sha256(data).hexdigest()}.docx'
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    tid = cx.execute('insert into template(report_type,name,structure,docx_path) values(?,?,?,?)',
                     (report_type, name, jd(chapters), str(dest))).lastrowid
    log(cx, actor, 'template_import', 'template', tid, {'name': name, **summary(chapters)})
    return tid


def _view(t, full=False, types=None):
    st = jl(t.pop('structure'))
    t.update(type_name=(types if types is not None else names()).get(t['report_type'], t['report_type']), counts=summary(st))
    if full:
        t['chapters'] = [{'code': c['code'], 'title': c['title'], 'dept': c['dept'], 'guide': c['guide'],
                          'sections': [{k: s[k] for k in ('code', 'title', 'dept', 'guide', 'kind')} for s in c['sections']]}
                         for c in st]
    return t


@r.get('/templates')
def list_templates(u=Depends(current_user)):
    cx = connect()
    try:
        q = 'select * from template' + ('' if can(u, 'admin') else ' where active=1') + ' order by id desc'
        types = names(cx)
        return [_view(t, types=types) for t in rows(cx, q)]
    finally:
        cx.close()


@r.get('/templates/{tid}')
def get_template(tid: int, u=Depends(current_user)):
    cx = connect()
    try:
        t = row(cx, 'select * from template where id=?', tid)
    finally:
        cx.close()
    if not t:
        raise err(404, 'not_found', '找不到範本')
    return _view(t, full=True)


@r.post('/templates/import', status_code=201)
def upload_template(docx: UploadFile = File(...), xlsx: UploadFile | None = File(None),
                    name: str = Form(...), report_type: str = Form('agm'), u=Depends(current_user)):
    need(can(u, 'admin'))
    with tempfile.TemporaryDirectory() as d:
        paths = {}
        for k, f in (('docx', docx), ('xlsx', xlsx)):
            if f is not None and f.filename:
                paths[k] = Path(d) / f'{k}.{k}'
                with paths[k].open('wb') as out:
                    shutil.copyfileobj(f.file, out)
        with tx() as cx:
            tid = import_template(cx, paths['docx'], paths.get('xlsx'), name.strip(), report_type, u['account'])
    return get_template(tid, u)


MAGIC = {'.pdf': b'%PDF', '.docx': b'PK'}
CONVERTING = threading.BoundedSemaphore(1)     # 同時只轉一份，避免拖慢整個系統


def _save_upload(f, dest, limit_mb):
    """邊收邊存，超過上限立刻停止（不必等整個檔案收完）。"""
    limit, n = limit_mb * 1024 * 1024, 0
    with dest.open('wb') as out:
        while chunk := f.read(1024 * 1024):
            n += len(chunk)
            if n > limit:
                raise err(400, 'too_large', f'檔案超過 {limit_mb} MB')
            out.write(chunk)


@r.post('/templates/convert', status_code=201)
def convert_report(file: UploadFile = File(...), name: str = Form(...), report_type: str = Form('agm'),
                   u=Depends(current_user)):
    """上傳去年的年報（PDF 或 Word），轉成範本並匯入。"""
    need(can(u, 'admin'))
    suffix = Path(file.filename or '').suffix.lower()
    if suffix not in MAGIC:
        raise err(400, 'bad_file', '只接受 PDF（.pdf）或 Word（.docx）年報')
    if not name.strip():
        raise err(400, 'bad_name', '請填範本名稱')
    if not CONVERTING.acquire(blocking=False):
        raise err(429, 'busy', '另一份年報正在轉換，請稍後再試')
    try:
        with tempfile.TemporaryDirectory() as d:
            tid, st = _convert_and_import(file, suffix, name, report_type, u, Path(d))
    finally:
        CONVERTING.release()
    res = get_template(tid, u)
    res['convert'] = st
    return res


def _convert_and_import(file, suffix, name, report_type, u, d):
    src, out, xl = d / f'source{suffix}', d / 'template.docx', d / 'mapping.xlsx'
    _save_upload(file.file, src, config.MAX_UPLOAD_MB)
    with src.open('rb') as f:
        if not f.read(4).startswith(MAGIC[suffix]):
            raise err(400, 'bad_file', f'檔案內容不是 {suffix[1:].upper()}')
    try:
        st = convert_isolated(src, out, xl, timeout=config.CONVERT_TIMEOUT,
                              max_pages=config.MAX_PDF_PAGES, max_unzipped_mb=config.MAX_DOCX_UNZIPPED_MB)
    except ConvertTimeout as e:
        raise err(400, 'convert_timeout', str(e))
    except ValueError as e:
        raise err(400, 'convert_failed', str(e))
    with tx() as cx:
        tid = import_template(cx, out, xl, name.strip(), report_type, u['account'])
        log(cx, u['account'], 'template_convert', 'template', tid, {'file': file.filename, **st})
    return tid, st


@r.get('/templates/{tid}/template.docx')
def download_template(tid: int, u=Depends(current_user)):
    need(can(u, 'admin'))
    cx = connect()
    try:
        t = row(cx, 'select name, docx_path from template where id=?', tid)
    finally:
        cx.close()
    if not t or not Path(t['docx_path']).is_file():
        raise err(404, 'not_found', '找不到範本檔')
    return FileResponse(t['docx_path'], media_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                        headers={'Content-Disposition': f"attachment; filename*=UTF-8''{quote(t['name'])}.docx"})


class TemplatePatch(BaseModel):
    name: str | None = None
    active: bool | None = None


@r.put('/templates/{tid}')
def update_template(tid: int, b: TemplatePatch, u=Depends(current_user)):
    need(can(u, 'admin'))
    ch = {k: int(v) if isinstance(v, bool) else v for k, v in b.model_dump(exclude_unset=True).items()}
    with tx() as cx:
        if not row(cx, 'select 1 from template where id=?', tid):
            raise err(404, 'not_found', '找不到範本')
        if ch:
            cx.execute(f'update template set {",".join(f"{k}=?" for k in ch)} where id=?', (*ch.values(), tid))
            log(cx, u['account'], 'template_update', 'template', tid, ch)
    return get_template(tid, u)
