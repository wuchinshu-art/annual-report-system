"""上傳 Word 的節（例如會計師出具的財報）：整份 .docx 原樣保存，匯出時原樣嵌入。

檔案以 SHA-256 命名存在 DATA_DIR/attachments/，同一份檔案只存一次；版本只記檔案雜湊（section_version.file_sha256）。
版本內容（content）是從 Word 讀出的文字預覽，給畫面顯示與版本比較用；匯出用的是原檔。
"""
import hashlib, tempfile
from pathlib import Path
from urllib.parse import quote
from docx import Document
from docx.oxml.ns import qn
from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import FileResponse
from . import config
from .audit import log
from .auth import current_user
from .db import connect, row, tx
from .errors import err, need
from .files import attachment_path, store
from .perm import can
from .report_convert import check_docx
from .reports import _hold_lock, _section, _version
from .templates import _save_upload

r = APIRouter()
DOCX_MIME = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
MAX_PREVIEW_BLOCKS = 3000          # 預覽只是給人看、給比較用；太長的財報只取前面


def _text(el):
    return ''.join(t.text or '' for t in el.iter(qn('w:t'))).strip()


def _p(text):
    return {'type': 'paragraph', 'content': [{'type': 'text', 'text': text}]} if text else {'type': 'paragraph'}


def _table(tbl):
    trs = []
    for tr in tbl.iterchildren(qn('w:tr')):
        cells = []
        for tc in tr.iterchildren(qn('w:tc')):
            span = tc.find(f'{qn("w:tcPr")}/{qn("w:gridSpan")}')
            cell = {'type': 'tableCell', 'content': [_p(_text(tc))]}
            if span is not None and int(span.get(qn('w:val'), 1)) > 1:
                cell['attrs'] = {'colspan': int(span.get(qn('w:val')))}
            cells.append(cell)
        if cells:
            trs.append({'type': 'tableRow', 'content': cells})
    return {'type': 'table', 'content': trs} if trs else None


def preview(path):
    """Word 內文 → 編輯器格式的文字預覽（段落、標題、表格；不含格式與圖片）。"""
    doc = Document(path)
    styles = {s.style_id: s.name for s in doc.styles}
    out, more = [], False
    for el in doc.element.body.iterchildren():
        if len(out) >= MAX_PREVIEW_BLOCKS:
            more = True
            break
        if el.tag == qn('w:tbl'):
            if t := _table(el):
                out.append(t)
        elif el.tag == qn('w:p') and (text := _text(el)):
            sid = el.find(f'{qn("w:pPr")}/{qn("w:pStyle")}')
            name = styles.get(sid.get(qn('w:val'))) if sid is not None else None
            lvl = int(name.split()[-1]) if name and name.startswith('Heading ') and name.split()[-1].isdigit() else 0
            out.append({'type': 'heading', 'attrs': {'level': min(max(lvl, 2), 4)}, 'content': [{'type': 'text', 'text': text}]}
                       if lvl else _p(text))
    if more:
        out.append(_p(f'（預覽只顯示前 {MAX_PREVIEW_BLOCKS} 段，完整內容請下載原檔）'))
    return {'type': 'doc', 'content': out or [_p('（這份 Word 沒有文字）')]}


@r.post('/sections/{sid}/upload')
def upload(sid: int, file: UploadFile = File(...), base_ver: int = Form(...), u=Depends(current_user)):
    """上傳 Word 成為這一節的新版本；條件同編輯（要拿得到編輯鎖、base_ver 是目前版本）。"""
    name = Path(file.filename or '').name
    if Path(name).suffix.lower() != '.docx':
        raise err(400, 'bad_file', '只接受 Word（.docx）檔；舊版 .doc 請先用 Word 另存成 .docx')
    with tempfile.TemporaryDirectory() as d:
        src = Path(d) / 'upload.docx'
        _save_upload(file.file, src, config.MAX_UPLOAD_MB)
        try:
            check_docx(src, config.MAX_DOCX_UNZIPPED_MB)
            content = preview(src)
        except ValueError as e:
            raise err(400, 'bad_file', str(e))
        except Exception:
            raise err(400, 'bad_file', 'Word 檔讀不到，請確認檔案沒有損壞、沒有加密')
        data = src.read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        with tx() as cx:
            rep, s = _section(cx, u, sid)
            if s['kind'] != 'upload':
                raise err(400, 'not_upload_section', '這一節是線上編輯，不是上傳 Word 的節')
            need(can(u, 'section.edit', rep, s), '你不能編輯這一節（不是撰稿人或狀態不是草稿）')
            _hold_lock(cx, u, s)
            if base_ver != s['current_ver']:
                raise err(409, 'version_conflict', f'這一節已經有新版本（v{s["current_ver"]}），請重新載入')
            cur = row(cx, 'select file_sha256 from section_version where section_id=? and ver=?', sid, s['current_ver'])
            if cur['file_sha256'] == sha:
                return {'ver': s['current_ver'], 'changed': False}
            store(cx, data, name, DOCX_MIME, u['account'])
            ver = s['current_ver'] + 1
            _version(cx, sid, ver, content, 'manual', u['account'], file_sha256=sha)
            cx.execute('update section set current_ver=? where id=?', (ver, sid))
            log(cx, u['account'], 'section_upload', 'section', sid, {'ver': ver, 'file': name, 'size': len(data), 'sha256': sha})
    return {'ver': ver, 'changed': True}


@r.get('/sections/{sid}/file')
def download(sid: int, ver: int | None = None, u=Depends(current_user)):
    """下載某一版（預設目前版本）上傳的原檔。"""
    cx = connect()
    try:
        rep, s = _section(cx, u, sid)
        need(can(u, 'section.read', rep, s))
        f = row(cx, '''select a.sha256, a.file_name from section_version v join attachment a on a.sha256=v.file_sha256
                       where v.section_id=? and v.ver=?''', sid, ver or s['current_ver'])
    finally:
        cx.close()
    if not f or not attachment_path(f['sha256']).is_file():
        raise err(404, 'not_found', '這一版沒有上傳的檔案')
    return FileResponse(attachment_path(f['sha256']), media_type=DOCX_MIME,
                        headers={'Content-Disposition': f"attachment; filename*=UTF-8''{quote(f['file_name'])}"})
