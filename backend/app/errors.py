from fastapi import HTTPException


def err(status, code, message):
    return HTTPException(status, {'error': code, 'message': message})


def need(ok, message='沒有權限', status=403, code='forbidden'):
    if not ok:
        raise err(status, code, message)
