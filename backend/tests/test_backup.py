"""每日備份腳本。"""
import json, sqlite3, time
from app import config
from scripts import backup


def test_backup(world, rep, tmp_path, monkeypatch):
    dest = tmp_path / 'bk'
    att = config.DATA_DIR / 'attachments'
    att.mkdir(exist_ok=True)
    (att / ('a' * 64)).write_bytes(b'file-a')
    (att / 'x.part').write_bytes(b'half')                                   # 寫到一半的檔案不備份
    r = backup.run(dest, keep=2)
    day = dest / r['backup'].split('/')[-1]
    assert (day / 'app.db').is_file() and json.loads((day / 'manifest.json').read_text())['user_version'] == r['user_version']
    cx = sqlite3.connect(day / 'app.db')
    assert cx.execute('select title from report').fetchone()[0] == rep['title']
    assert r['files']['templates']['files'] == 1 and r['files']['attachments'] == {'files': 1, 'copied': 1, 'bytes': 6}
    assert (dest / 'attachments' / ('a' * 64)).read_bytes() == b'file-a' and not (dest / 'attachments' / 'x.part').exists()

    # 第二次：已備份的檔案不重複複製；只保留最新 2 份
    (att / ('b' * 64)).write_bytes(b'file-b')
    names = []
    for _ in range(3):
        time.sleep(1.05)                                                    # 目錄名稱精確到秒
        r = backup.run(dest, keep=2)
        names.append(r['backup'].split('/')[-1])
    assert r['files']['attachments']['copied'] == 0 and r['files']['attachments']['files'] == 2
    days = sorted(d.name for d in dest.iterdir() if backup.DAY.match(d.name))
    assert days == names[-2:]
    assert (dest / 'attachments' / ('b' * 64)).is_file()


def test_backup_cli(world, tmp_path, capsys):
    assert backup.main(['--dest', str(tmp_path / 'bk'), '--keep', '3']) == 0
    assert '已備份到' in capsys.readouterr().out


def test_backup_missing_db(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(config, 'DB_PATH', tmp_path / 'none.db')
    assert backup.main(['--dest', str(tmp_path / 'bk')]) == 1
    assert '備份失敗' in capsys.readouterr().err
    assert not any((tmp_path / 'bk').glob('.*.part'))
