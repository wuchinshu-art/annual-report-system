import os
from pathlib import Path

env = os.environ.get
DATA_DIR = Path(env('DATA_DIR', Path(__file__).resolve().parents[2] / 'data'))
DB_PATH = Path(env('DB_PATH', DATA_DIR / 'app.db'))
APP_ENV = env('APP_ENV', 'development')          # production 時禁止 AUTH_DEV
AUTH_DEV = env('AUTH_DEV') == '1'                 # 開發用假登入：不連 AD、不驗密碼
ADMIN_ACCOUNTS = {a.strip().lower() for a in env('ADMIN_ACCOUNTS', '').split(',') if a.strip()}
SESSION_HOURS = int(env('SESSION_HOURS', '8'))
COOKIE_SECURE = env('COOKIE_SECURE', '1' if APP_ENV == 'production' else '0') == '1'
LDAP_URL = env('LDAP_URL', '')                    # ldaps://dc1.bonsai.local
LDAP_DOMAIN = env('LDAP_DOMAIN', 'bonsai')        # bind 用 帳號@網域
LDAP_BASE_DN = env('LDAP_BASE_DN', '')
LDAP_ADMIN_GROUP = env('LDAP_ADMIN_GROUP', '')    # memberOf 含此 DN 即 admin
LDAP_PM_GROUP = env('LDAP_PM_GROUP', '')          # memberOf 含此 DN 即 pm（選用）
# 年報轉範本的限制（上傳大小、PDF 頁數、Word 解壓後大小、單次轉換秒數）
MAX_UPLOAD_MB = int(env('MAX_UPLOAD_MB', '100'))
MAX_PDF_PAGES = int(env('MAX_PDF_PAGES', '500'))
MAX_DOCX_UNZIPPED_MB = int(env('MAX_DOCX_UNZIPPED_MB', '300'))
MAX_IMAGE_MB = int(env('MAX_IMAGE_MB', '10'))        # 內文圖片大小上限
CONVERT_TIMEOUT = float(env('CONVERT_TIMEOUT', '180'))
BACKUP_KEEP = int(env('BACKUP_KEEP', '10'))       # migration 前自動備份保留份數
LOCK_TTL_MIN = int(env('LOCK_TTL_MIN', '15'))     # 編輯鎖沒有續約多久後失效（分鐘）
FRONTEND_DIST = Path(env('FRONTEND_DIST', Path(__file__).resolve().parents[2] / 'frontend' / 'dist'))

if AUTH_DEV and APP_ENV == 'production':
    raise SystemExit('AUTH_DEV=1 不可用於 production')
