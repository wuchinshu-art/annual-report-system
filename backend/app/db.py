import json, sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from . import config

SCHEMA = Path(__file__).with_name('schema.sql')
MIGRATIONS = Path(__file__).resolve().parents[1] / 'migrations'


def now():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def connect():
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    cx = sqlite3.connect(config.DB_PATH, isolation_level=None, check_same_thread=False)
    cx.row_factory = sqlite3.Row
    for p in ('journal_mode=wal', 'foreign_keys=on', 'busy_timeout=5000', 'synchronous=normal'):
        cx.execute(f'pragma {p}')
    return cx


def backup(cx, tag):
    """用 SQLite 線上備份 API 複製一份資料庫到 DB 旁的 backups/，只留最新 BACKUP_KEEP 份。"""
    d = config.DB_PATH.parent / 'backups'
    d.mkdir(parents=True, exist_ok=True)
    dest = d / f'{config.DB_PATH.stem}-{tag}-{datetime.now().strftime("%Y%m%d-%H%M%S")}.db'
    out = sqlite3.connect(dest)
    try:
        cx.backup(out)
    finally:
        out.close()
    for old in sorted(d.glob(f'{config.DB_PATH.stem}-*.db'), key=lambda p: p.stat().st_mtime)[:-max(config.BACKUP_KEEP, 1)]:
        old.unlink()
    return dest


def migrate():
    cx = connect()
    v = cx.execute('pragma user_version').fetchone()[0]
    steps = [SCHEMA] + sorted(MIGRATIONS.glob('[0-9][0-9][0-9]_*.sql')) if MIGRATIONS.exists() else [SCHEMA]
    if 0 < v < len(steps):                  # 已有資料、又有新的 migration：先備份
        print(f'資料庫第 {v} 版 → 第 {len(steps)} 版，已備份到 {backup(cx, f"v{v}")}', flush=True)
    for n, f in enumerate(steps, 1):
        if n > v:
            # foreign_keys 只能在交易外切換；關掉才能重建被參照的表，commit 前檢查參照仍然完整
            cx.execute('pragma foreign_keys=off')
            cx.executescript(f'begin;{f.read_text(encoding="utf-8")};pragma user_version={n};')
            bad = cx.execute('pragma foreign_key_check').fetchall()
            if bad:
                cx.execute('rollback')
                raise SystemExit(f'migration {n} 破壞了外鍵參照：{[tuple(b) for b in bad][:5]}')
            cx.execute('commit')
            cx.execute('pragma foreign_keys=on')
    cx.close()


@contextmanager
def tx():
    cx = connect()
    try:
        cx.execute('begin immediate')
        yield cx
        cx.execute('commit')
    except BaseException:
        cx.execute('rollback')
        raise
    finally:
        cx.close()


def rows(cx, sql, *a):
    return [dict(r) for r in cx.execute(sql, a)]


def row(cx, sql, *a):
    r = cx.execute(sql, a).fetchone()
    return dict(r) if r else None


def jl(s):
    return json.loads(s) if isinstance(s, str) else s


def jd(o):
    return json.dumps(o, ensure_ascii=False, separators=(',', ':'))
