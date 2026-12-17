from .db import jd


def log(cx, actor, action, target_type=None, target_id=None, detail=None, ip=None):
    cx.execute('insert into audit_log(actor,action,target_type,target_id,detail,ip) values(?,?,?,?,?,?)',
               (actor, action, target_type, target_id, None if detail is None else jd(detail), ip))
