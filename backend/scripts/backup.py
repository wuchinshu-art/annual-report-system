"""每日備份：資料庫＋範本＋上傳檔案。

用法：python -m scripts.backup [--dest 備份目錄] [--keep 30]
（正式環境由 systemd timer 每天執行，見 deploy/annual-report-backup.timer）

備份目錄的結構：
  20261218-023000/app.db         當天的資料庫（SQLite 線上備份，服務不必停；備份後做 integrity_check）
  20261218-023000/manifest.json  當天的檔案清單、大小、資料庫版本
  templates/  attachments/       範本與上傳檔案。檔名就是內容的 SHA-256、寫入後不會再改，
                                 所以各天共用一份，只複製新增的檔案（不會每天重複複製）
只保留最新 --keep 份每日資料庫；共用的檔案不刪（舊的每日備份可能還用得到）。

還原：停止服務 → 把某一天的 app.db 複製回 DATA_DIR/app.db → 把 templates/、attachments/ 複製回 DATA_DIR（已存在的檔案相同，可直接覆蓋）→ 啟動服務。
"""
import argparse, json, re, shutil, sqlite3, sys
from datetime import datetime
from pathlib import Path
from app import config

DAY = re.compile(r'^\d{8}-\d{6}$')
POOLS = ('templates', 'attachments')


def _copy_new(src: Path, dst: Path):
    """只複製 dst 沒有（或大小不同）的檔案；回傳 (檔案數, 新複製數, 總位元組)。"""
    n = new = size = 0
    if not src.is_dir():
        return n, new, size
    dst.mkdir(parents=True, exist_ok=True)
    for f in sorted(src.iterdir()):
        if not f.is_file() or f.suffix == '.part':
            continue
        n += 1
        size += f.stat().st_size
        t = dst / f.name
        if t.is_file() and t.stat().st_size == f.stat().st_size:
            continue
        tmp = t.with_name(t.name + '.part')
        shutil.copy2(f, tmp)
        tmp.replace(t)
        new += 1
    return n, new, size


def run(dest: Path, keep: int, db: Path | None = None, data: Path | None = None):
    db, data = db or config.DB_PATH, data or config.DATA_DIR
    if not db.is_file():
        raise FileNotFoundError(f'找不到資料庫 {db}')
    dest.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    work = dest / f'.{stamp}.part'
    work.mkdir()
    try:
        src, out = sqlite3.connect(db), sqlite3.connect(work / 'app.db')
        try:
            src.backup(out)
            ok = out.execute('pragma integrity_check').fetchone()[0]
            ver = out.execute('pragma user_version').fetchone()[0]
        finally:
            src.close()
            out.close()
        if ok != 'ok':
            raise RuntimeError(f'備份的資料庫檢查失敗：{ok}')
        files = {}
        for p in POOLS:
            n, new, size = _copy_new(data / p, dest / p)
            files[p] = {'files': n, 'copied': new, 'bytes': size}
        manifest = {'at': datetime.now().isoformat(timespec='seconds'), 'db': str(db), 'db_bytes': (work / 'app.db').stat().st_size,
                    'user_version': ver, 'files': files}
        (work / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
        work.rename(dest / stamp)
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise
    days = sorted(d for d in dest.iterdir() if d.is_dir() and DAY.match(d.name))
    removed = [d.name for d in days[:-max(keep, 1)]]
    for name in removed:
        shutil.rmtree(dest / name)
    for d in dest.glob('.*.part'):                    # 之前中斷留下的半成品
        shutil.rmtree(d, ignore_errors=True)
    return {'backup': str(dest / stamp), **manifest, 'removed': removed}


def main(argv=None):
    ap = argparse.ArgumentParser(description='每日備份資料庫、範本與上傳檔案')
    ap.add_argument('--dest', type=Path, default=config.BACKUP_DIR, help=f'備份目錄（預設 BACKUP_DIR＝{config.BACKUP_DIR}）')
    ap.add_argument('--keep', type=int, default=config.BACKUP_DAYS, help=f'保留幾份每日備份（預設 BACKUP_DAYS＝{config.BACKUP_DAYS}）')
    a = ap.parse_args(argv)
    try:
        r = run(a.dest, a.keep)
    except Exception as e:
        print(f'備份失敗：{e}', file=sys.stderr)
        return 1
    f = r['files']
    print(f"已備份到 {r['backup']}：資料庫 {r['db_bytes'] // 1024} KB（第 {r['user_version']} 版）、"
          f"範本 {f['templates']['files']} 個（新增 {f['templates']['copied']}）、上傳檔案 {f['attachments']['files']} 個（新增 {f['attachments']['copied']}）"
          + (f"；刪除舊備份 {', '.join(r['removed'])}" if r['removed'] else ''))
    return 0


if __name__ == '__main__':
    sys.exit(main())
