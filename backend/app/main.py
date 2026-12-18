import threading
from contextlib import asynccontextmanager
from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from . import approvals, attachments, auth, config, editions, flows, notify, reminders, report_types, reports, section_files, templates, users
from .db import connect, migrate


@asynccontextmanager
async def lifespan(_):
    migrate()
    stop = threading.Event()
    if config.SMTP_HOST:                     # 背景：每天的截止提醒、寄通知信
        threading.Thread(target=notify.run_worker, args=(stop, reminders.maybe_run), name='mail', daemon=True).start()
    yield
    stop.set()


app = FastAPI(title='年報編製系統', lifespan=lifespan)
api = APIRouter(prefix='/api')
for m in (auth, users, report_types, templates, reports, section_files, attachments, approvals, editions, flows, notify):
    api.include_router(m.r)


@api.get('/health')
def health():
    cx = connect()
    try:
        cx.execute('select 1')
        return {'ok': True, 'dev_login': config.AUTH_DEV}
    finally:
        cx.close()


app.include_router(api)


@app.exception_handler(HTTPException)
async def http_error(_, e):
    body = e.detail if isinstance(e.detail, dict) else {'error': 'http', 'message': str(e.detail)}
    return JSONResponse(body, e.status_code)


@app.exception_handler(RequestValidationError)
async def bad_request(_, e):
    return JSONResponse({'error': 'validation', 'message': '欄位不正確', 'detail': e.errors()}, 422)


# index.html 每次都要向伺服器確認（不然更新後瀏覽器還在用舊版）；assets 檔名含內容雜湊，可以長期快取
NO_CACHE = {'Cache-Control': 'no-cache'}
IMMUTABLE = 'public, max-age=31536000, immutable'


@app.middleware('http')
async def cache_headers(request, call_next):
    notify.BASE_URL.set(str(request.base_url))      # 通知信連結（沒設定 APP_URL 時）
    resp = await call_next(request)
    if request.url.path.startswith('/assets/') and resp.status_code == 200:
        resp.headers['Cache-Control'] = IMMUTABLE
    elif request.url.path.startswith('/api/'):
        resp.headers.setdefault('Cache-Control', 'no-store')
    return resp


if config.FRONTEND_DIST.exists():   # 正式環境由 nginx 提供；開發時方便直接用 uvicorn 開
    app.mount('/assets', StaticFiles(directory=config.FRONTEND_DIST / 'assets'), name='assets')

    @app.get('/{path:path}', include_in_schema=False)
    def spa(path: str):
        if path.startswith('api/'):
            return JSONResponse({'error': 'not_found', 'message': '找不到'}, 404)
        return FileResponse(config.FRONTEND_DIST / 'index.html', headers=NO_CACHE)
