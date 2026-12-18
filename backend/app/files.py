"""上傳檔案的存放：DATA_DIR/attachments/<sha256>（同一份檔案只存一次，不分類型）。"""
import hashlib
from . import config
from .db import now


def attachment_path(sha):
    return config.DATA_DIR / 'attachments' / sha


def store(cx, data, name, mime, actor):
    """存檔（已存在就沿用）並登記到 attachment；回傳 sha256。"""
    sha = hashlib.sha256(data).hexdigest()
    dest = attachment_path(sha)
    if not dest.is_file():
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix('.part')
        tmp.write_bytes(data)
        tmp.replace(dest)
    cx.execute('insert or ignore into attachment(sha256,file_name,mime,size,created_by,created_at) values(?,?,?,?,?,?)',
               (sha, name, mime, len(data), actor, now()))
    return sha
