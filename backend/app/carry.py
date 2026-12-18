"""沿用去年內容：建立報告時，以前一份同類型報告最後一次定版的內容當底稿。

對應方式：同章名＋同節名 → 只有節名相同（去年只有一節叫這個名字）。名稱比對前去掉空白、全形半形一致。
上傳 Word 的節（財報）不帶：每年都是新的會計師報告。內文圖片一併帶過來（改成新節的網址並登記到新節）。
"""
import copy, re, unicodedata
from .db import jl, row, rows
from .errors import err, need
from .perm import can

IMAGE_SRC = re.compile(r'^/api/sections/(\d+)/images/([0-9a-f]{64})$')     # 同 attachments.IMAGE_SRC


def norm(s):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', s or ''))


def last_frozen(cx, rid):
    return row(cx, 'select id, label, section_vers, frozen_at from edition where report_id=? and frozen_at is not null order by id desc limit 1', rid)


def load_source(cx, u, prev_id, report_type, year):
    """檢查並讀出去年報告各節的定版內容。"""
    prev = row(cx, 'select * from report where id=?', prev_id)
    if not prev or not can(u, 'report.manage', prev):
        raise err(400, 'bad_prev', '找不到要沿用的報告（只能沿用自己負責的報告）')
    if prev['report_type'] != report_type:
        raise err(400, 'bad_prev', '只能沿用同一種報告')
    if prev['year'] >= year:
        raise err(400, 'bad_prev', '只能沿用較早年度的報告')
    ed = last_frozen(cx, prev_id)
    need(ed, f"「{prev['title']}」還沒有定版過，不能沿用", 400, 'bad_prev')
    vers = jl(ed['section_vers'])
    secs = rows(cx, '''select s.id, s.code, s.title, s.kind, c.title chapter from section s join chapter c on c.id=s.chapter_id
                       where c.report_id=? order by c.seq, s.seq''', prev_id)
    for s in secs:
        v = row(cx, 'select content from section_version where section_id=? and ver=?', s['id'], vers.get(str(s['id'])))
        s['content'] = jl(v['content']) if v else None
    by_pair = {(norm(s['chapter']), norm(s['title'])): s for s in secs}
    titles = {}
    for s in secs:
        titles.setdefault(norm(s['title']), []).append(s)
    return {'report': prev, 'edition': ed['label'], 'by_pair': by_pair, 'by_title': {k: v[0] for k, v in titles.items() if len(v) == 1}}


def match(src, chapter_title, s):
    if s['kind'] == 'upload':
        return None
    m = src['by_pair'].get((norm(chapter_title), norm(s['title']))) or src['by_title'].get(norm(s['title']))
    return m if m and m['kind'] == 'rich' and m['content'] else None


def carry_content(cx, content, old_sid, new_sid, actor):
    """把內文圖片的網址改成新節的，並把圖片登記到新節（不重新上傳，檔案共用）。"""
    doc = copy.deepcopy(content)
    seen = set()

    def walk(n):
        if n.get('type') == 'image':
            a = n.get('attrs') or {}
            m = IMAGE_SRC.match(a.get('src') or '')
            if m and int(m[1]) == old_sid:
                sha = m[2]
                a['src'] = f'/api/sections/{new_sid}/images/{sha}'
                if sha not in seen:
                    seen.add(sha)
                    old = row(cx, "select file_name from section_attachment where section_id=? and sha256=? and kind='image'", old_sid, sha)
                    if old:
                        cx.execute("insert into section_attachment(section_id,sha256,kind,file_name,created_by) values(?,?,'image',?,?)",
                                   (new_sid, sha, old['file_name'], actor))
        for c in n.get('content', []):
            walk(c)
    walk(doc)
    return doc
