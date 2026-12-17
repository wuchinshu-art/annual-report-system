"""報告類型（股東會年報、永續報告書…）：admin 可以新增、改名、停用；沒被用到的可以刪除。

範本與報告都掛在一個類型下；同一類型每年只能建立一本報告。
"""
import re
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from .audit import log
from .auth import current_user
from .db import connect, row, rows, tx
from .errors import err, need
from .perm import can

r = APIRouter()
CODE = re.compile(r'^[a-z][a-z0-9_]{1,29}$')


def names(cx=None):
    """{代碼: 名稱}，包含停用的類型（舊範本、舊報告還要顯示名稱）。"""
    own = cx is None
    cx = cx or connect()
    try:
        return {t['code']: t['name'] for t in rows(cx, 'select code, name from report_type')}
    finally:
        if own:
            cx.close()


def require_active(cx, code):
    t = row(cx, 'select * from report_type where code=?', code)
    if not t:
        raise err(400, 'bad_type', '報告類型不存在')
    if not t['active']:
        raise err(400, 'bad_type', f'報告類型「{t["name"]}」已停用')
    return t


def _list(cx, all_):
    q = '''select t.*, (select count(*) from template where report_type=t.code) templates,
                      (select count(*) from report where report_type=t.code) reports
           from report_type t''' + ('' if all_ else ' where t.active=1') + ' order by t.seq, t.created_at'
    return rows(cx, q)


@r.get('/report-types')
def list_types(u=Depends(current_user)):
    cx = connect()
    try:
        return _list(cx, can(u, 'admin'))
    finally:
        cx.close()


class TypeIn(BaseModel):
    code: str
    name: str
    description: str | None = None


class TypePatch(BaseModel):
    name: str | None = None
    description: str | None = None
    active: bool | None = None
    seq: int | None = None


def _get(cx, code):
    t = next((t for t in _list(cx, True) if t['code'] == code), None)
    if not t:
        raise err(404, 'not_found', '找不到報告類型')
    return t


def _name_free(cx, name, code=None):
    if not name.strip():
        raise err(400, 'bad_name', '請填類型名稱')
    if row(cx, 'select 1 from report_type where name=? and code<>?', name.strip(), code or ''):
        raise err(409, 'duplicate', f'已經有叫「{name.strip()}」的類型')


@r.post('/report-types', status_code=201)
def create_type(b: TypeIn, u=Depends(current_user)):
    need(can(u, 'admin'))
    code = b.code.strip().lower()
    if not CODE.match(code):
        raise err(400, 'bad_code', '代碼用 2–30 個英文小寫字母、數字或底線，英文字母開頭（例如 board_report）')
    with tx() as cx:
        if row(cx, 'select 1 from report_type where code=?', code):
            raise err(409, 'duplicate', f'代碼 {code} 已經用過')
        _name_free(cx, b.name)
        seq = cx.execute('select coalesce(max(seq), 0) + 1 from report_type').fetchone()[0]
        cx.execute('insert into report_type(code, name, description, seq) values(?,?,?,?)',
                   (code, b.name.strip(), (b.description or '').strip() or None, seq))
        log(cx, u['account'], 'report_type_create', 'report_type', None, {'code': code, 'name': b.name.strip()})
        return _get(cx, code)


@r.put('/report-types/{code}')
def update_type(code: str, b: TypePatch, u=Depends(current_user)):
    need(can(u, 'admin'))
    ch = b.model_dump(exclude_unset=True)
    with tx() as cx:
        _get(cx, code)
        if 'name' in ch:
            if ch['name'] is None:
                raise err(400, 'bad_name', '請填類型名稱')
            _name_free(cx, ch['name'], code)
            ch['name'] = ch['name'].strip()
        if 'description' in ch:
            ch['description'] = (ch['description'] or '').strip() or None
        if 'active' in ch:
            ch['active'] = int(bool(ch['active']))
        if ch:
            cx.execute(f'update report_type set {",".join(f"{k}=?" for k in ch)} where code=?', (*ch.values(), code))
            log(cx, u['account'], 'report_type_update', 'report_type', None, {'code': code, **ch})
        return _get(cx, code)


@r.delete('/report-types/{code}', status_code=204)
def delete_type(code: str, u=Depends(current_user)):
    need(can(u, 'admin'))
    with tx() as cx:
        t = _get(cx, code)
        if t['templates'] or t['reports']:
            raise err(409, 'in_use', f'「{t["name"]}」已有 {t["templates"]} 份範本、{t["reports"]} 本報告，只能停用不能刪除')
        cx.execute('delete from flow_def where report_type=?', (code,))      # 該類型的簽核路線一併刪除
        cx.execute('delete from report_type where code=?', (code,))
        log(cx, u['account'], 'report_type_delete', 'report_type', None, {'code': code, 'name': t['name']})
