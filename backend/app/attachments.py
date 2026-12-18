"""內文圖片與參考附件。

- 圖片：線上編輯的節插入的圖（PNG、JPEG、GIF），內文以 /api/sections/{sid}/images/{sha} 引用，匯出時放進 Word。
- 參考附件：撰稿過程的佐證資料（PDF、Office 檔等），只供下載，不匯出。
兩者都只認得「上傳到這一節」的檔案：看得到這一節內容的人才能讀，別節的檔案即使知道雜湊也讀不到。
"""
import re, tempfile
from pathlib import Path
from urllib.parse import quote
from docx.image.exceptions import UnrecognizedImageError
from docx.image.image import Image
from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.responses import FileResponse
from . import config
from .audit import log
from .auth import current_user
from .db import connect, now, row, rows, tx
from .errors import err, need
from .files import attachment_path, store
from .perm import can
from .reports import _hold_lock, _section
from .templates import _save_upload

r = APIRouter()
IMAGE_TYPES = {'image/png', 'image/jpeg', 'image/gif'}     # 瀏覽器與 Word 都能顯示；不收 SVG（可夾帶指令碼）
IMAGE_SRC = re.compile(r'^/api/sections/(\d+)/images/([0-9a-f]{64})$')
FILE_TYPES = {
    '.pdf': 'application/pdf', '.txt': 'text/plain', '.csv': 'text/csv',
    '.doc': 'application/msword', '.xls': 'application/vnd.ms-excel', '.ppt': 'application/vnd.ms-powerpoint',
    '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    '.xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    '.pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
    '.odt': 'application/vnd.oasis.opendocument.text', '.ods': 'application/vnd.oasis.opendocument.spreadsheet',
    '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.gif': 'image/gif',
}
NOSNIFF = {'X-Content-Type-Options': 'nosniff'}


def _receive(file, limit_mb):
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / 'upload'
        _save_upload(file.file, p, limit_mb)
        return p.read_bytes()


def image_shas(doc):
    """內文引用的圖片 → [(sid, sha)]。"""
    out = []

    def walk(n):
        if n.get('type') == 'image' and (m := IMAGE_SRC.match((n.get('attrs') or {}).get('src') or '')):
            out.append((int(m[1]), m[2]))
        for c in n.get('content', []):
            walk(c)
    walk(doc)
    return out


# ---- 內文圖片 ----

@r.post('/sections/{sid}/images')
def upload_image(sid: int, file: UploadFile = File(...), u=Depends(current_user)):
    name = Path(file.filename or 'image').name
    data = _receive(file, config.MAX_IMAGE_MB)
    try:
        img = Image.from_blob(data)
    except (UnrecognizedImageError, Exception):
        img = None
    if img is None or img.content_type not in IMAGE_TYPES:
        raise err(400, 'bad_image', '只接受 PNG、JPEG、GIF 圖片')
    with tx() as cx:
        rep, s = _section(cx, u, sid)
        if s['kind'] == 'upload':
            raise err(400, 'upload_section', '這一節要上傳 Word 檔，不能插入圖片')
        need(can(u, 'section.edit', rep, s), '你不能編輯這一節（不是撰稿人或狀態不是草稿）')
        _hold_lock(cx, u, s)
        sha = store(cx, data, name, img.content_type, u['account'])
        if not row(cx, "select 1 from section_attachment where section_id=? and sha256=? and kind='image'", sid, sha):
            cx.execute("insert into section_attachment(section_id,sha256,kind,file_name,created_by) values(?,?,'image',?,?)",
                       (sid, sha, name, u['account']))
            log(cx, u['account'], 'section_image', 'section', sid, {'file': name, 'size': len(data), 'sha256': sha})
    return {'src': f'/api/sections/{sid}/images/{sha}', 'name': name, 'width': img.px_width, 'height': img.px_height}


@r.get('/sections/{sid}/images/{sha}')
def get_image(sid: int, sha: str, u=Depends(current_user)):
    cx = connect()
    try:
        rep, s = _section(cx, u, sid)
        need(can(u, 'section.read', rep, s))
        a = row(cx, '''select a.mime from section_attachment sa join attachment a on a.sha256=sa.sha256
                       where sa.section_id=? and sa.sha256=? and sa.kind='image' ''', sid, sha)
    finally:
        cx.close()
    if not a or not attachment_path(sha).is_file():
        raise err(404, 'not_found', '找不到圖片')
    # 內容不會變（以雜湊命名），但要登入才能看：只讓瀏覽器自己快取
    return FileResponse(attachment_path(sha), media_type=a['mime'], headers={**NOSNIFF, 'Cache-Control': 'private, max-age=31536000, immutable'})


# ---- 參考附件 ----

def _files(cx, sid):
    return rows(cx, '''select sa.id, sa.file_name name, a.size, sa.created_by, u.name created_by_name, sa.created_at
                       from section_attachment sa join attachment a on a.sha256=sa.sha256 left join app_user u on u.account=sa.created_by
                       where sa.section_id=? and sa.kind='file' and sa.removed_at is null order by sa.id''', sid)


@r.get('/sections/{sid}/attachments')
def list_files(sid: int, u=Depends(current_user)):
    cx = connect()
    try:
        rep, s = _section(cx, u, sid)
        need(can(u, 'section.read', rep, s))
        out = _files(cx, sid)
        for f in out:
            f['can_remove'] = can(u, 'section.attach', rep, s) and (rep['owner'] == u['account'] or f['created_by'] == u['account'])
        return out
    finally:
        cx.close()


@r.post('/sections/{sid}/attachments', status_code=201)
def add_file(sid: int, file: UploadFile = File(...), u=Depends(current_user)):
    name = Path(file.filename or '').name
    mime = FILE_TYPES.get(Path(name).suffix.lower())
    if not mime:
        raise err(400, 'bad_file', '只接受 PDF、Word、Excel、PowerPoint、文字檔與圖片（' + '、'.join(sorted(FILE_TYPES)) + '）')
    data = _receive(file, config.MAX_UPLOAD_MB)
    with tx() as cx:
        rep, s = _section(cx, u, sid)
        need(can(u, 'section.attach', rep, s), '只有專案經理、撰稿人、審稿人可以上傳附件')
        sha = store(cx, data, name, mime, u['account'])
        fid = cx.execute("insert into section_attachment(section_id,sha256,kind,file_name,created_by) values(?,?,'file',?,?)",
                         (sid, sha, name, u['account'])).lastrowid
        log(cx, u['account'], 'section_attach', 'section', sid, {'id': fid, 'file': name, 'size': len(data), 'sha256': sha})
    return {'id': fid}


@r.get('/sections/{sid}/attachments/{fid}')
def get_file(sid: int, fid: int, u=Depends(current_user)):
    cx = connect()
    try:
        rep, s = _section(cx, u, sid)
        need(can(u, 'section.read', rep, s))
        f = row(cx, "select sha256, file_name from section_attachment where id=? and section_id=? and kind='file' and removed_at is null", fid, sid)
    finally:
        cx.close()
    if not f or not attachment_path(f['sha256']).is_file():
        raise err(404, 'not_found', '找不到附件')
    # 一律以下載方式回傳，不在瀏覽器內開啟
    return FileResponse(attachment_path(f['sha256']), media_type='application/octet-stream',
                        headers={**NOSNIFF, 'Content-Disposition': f"attachment; filename*=UTF-8''{quote(f['file_name'])}"})


@r.delete('/sections/{sid}/attachments/{fid}')
def remove_file(sid: int, fid: int, u=Depends(current_user)):
    """移除只是不再列出（檔案與紀錄保留，稽核可查）。"""
    with tx() as cx:
        rep, s = _section(cx, u, sid)
        f = row(cx, "select * from section_attachment where id=? and section_id=? and kind='file' and removed_at is null", fid, sid)
        if not f:
            raise err(404, 'not_found', '找不到附件')
        need(can(u, 'section.attach', rep, s) and u['account'] in (rep['owner'], f['created_by']), '只有上傳的人或專案經理可以移除附件')
        cx.execute('update section_attachment set removed_by=?, removed_at=? where id=?', (u['account'], now(), fid))
        log(cx, u['account'], 'section_detach', 'section', sid, {'id': fid, 'file': f['file_name']})
    return {'ok': True}
