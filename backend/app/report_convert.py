"""由去年的年報（PDF 或 Word）產生範本：讀章節架構、節內小標與表格表頭，套用年報範本.docx 的版型產生 Word 範本。

只保留「架構」：
- 章、節：PDF 取自目錄（沒有目錄時改由字級與「壹、」「一、」編號判斷）；Word 取自標題 1／2 樣式（沒有時改由編號判斷）。
- 節內小標：（一）→ 標題 3、1. → 標題 4。小標後若只寫「無此情形。」這類短答，放進填寫說明供參考。
- 表格：只留表頭；財務類表格（第一欄是「項目」或斜線表頭）連同第一欄列名；左欄標題右欄內容的表格轉成「項目／內容」。
- PDF 會加註「參考去年年報第 N 頁」；橫式（旋轉）頁面的表格無法可靠辨識，只在填寫說明註記頁碼。
不複製去年的內文數字與文字。
"""
import difflib, re, statistics, unicodedata
from functools import lru_cache
from pathlib import Path
from .template_build import AGM_DEPT, BASE, T, build, mapping_from

CH = re.compile(r'^([壹貳參参肆伍陸柒捌玖拾]+)\s*[、．.]\s*')
SEC = re.compile(r'^([一二三四五六七八九十]+)\s*[、．.]\s*')
SUB = re.compile(r'^[（(]\s*([一二三四五六七八九十]+)\s*[）)]\s*')
ITEM = re.compile(r'^(\d{1,2})\s*[.．、]\s*(?!\d)')
PAREN_NO = re.compile(r'^[（(]\s*\d{1,2}\s*[）)]\s*')
APPX = re.compile(r'^(附\s*錄|附\s*件)')
LEADER = re.compile(r'\s*(?:[.．…‥·・。]\s*){3,}\s*(\d{1,3})?\s*$')
TRAIL_NO = re.compile(r'\s+(\d{1,3})\s*$')
FOOTER = re.compile(r'^[-－–—\s]*\d{1,3}[-－–—\s]*$')
NUMERIC = re.compile(r'^[\d,，.．\-－()（）%％\s$＄]*$')
DATE_ONLY = re.compile(r'^[\d\s年月日/.\-~～()（）;；]+$')
FULL_DATE = re.compile(r'\d+年\d+月|\d+/\d+/\d+')
CJK_GAP = re.compile(r'(?<=[㐀-鿿])\s+(?=[㐀-鿿])')
DIAG = {'年度', '項目', '項', '目', '產品別', '產品', '地區', '期間', '職務別', '職務', '類別', '科目', '種類',
        '股份', '職稱', '條件', '身分別', '姓名', '比例', '年度及比例', '區域', '名稱'}


def norm(s):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', s or ''))


def strip_no(s):
    """去掉「壹、」「一、」「（一）」「1.」「（1）」等編號。"""
    for rx in (CH, SEC, SUB, ITEM, PAREN_NO):
        s = rx.sub('', s, count=1)
    return s.strip()


def is_head(text, rx, limit):
    """編號開頭、不長、不是句子；「（三）標題：無此情形。」只看冒號前。"""
    head = re.split(r'[:：]', text, maxsplit=1)[0].strip()
    return bool(rx.match(head)) and len(head) <= limit and not head.endswith(('。', '；', '，'))


# ── 表格 ────────────────────────────────────────────────
def _cell(s, first=False):
    parts = [p.strip() for p in (s or '').strip().split('\n') if p.strip()]
    if first and len(parts) == 2 and set(parts) & DIAG:
        return '／'.join(parts)               # 斜線表頭「年度／項目」
    return CJK_GAP.sub('', ''.join(parts))


def _valueish(raw):
    """表頭列出現像「資料」的格子：人名清單（甲/乙）、帶數字的長句。"""
    s = (raw or '').replace('\n', ' ').strip()
    return bool(re.search(r'[^\d\s]\s*/\s*[^\d\s]', s)) or (len(s) > 25 and bool(re.search(r'\d', s)))


def _labels(rows, limit=30):
    out = []
    for r in rows:
        c = _cell(r[0]) if r else ''
        if c and not NUMERIC.match(c) and not DATE_ONLY.match(c) and len(c) <= 30 and c not in out:
            out.append(c)
    return out if 0 < len(out) <= limit else []


def table_spec(data):
    """data：列×欄的文字（合併儲存格可為空字串）。回傳 (表頭, 列名清單或空白列數) 或 None。"""
    data = [[c or '' for c in r] for r in data if r and any((c or '').strip() for c in r)]
    if not data:
        return None
    n = len(data[0])
    if n < 2 or n > 25:
        return None
    head = [_cell(c, i == 0) for i, c in enumerate(data[0])]
    col0 = [_cell(r[0]) for r in data]
    labelish = sum(1 for c in col0 if c and not NUMERIC.match(c) and not DATE_ONLY.match(c))
    sparse = sum(1 for c in data[0][1:] if not c.strip()) * 2 >= n - 1
    kv = len(data) >= 3 and labelish >= 0.6 * len(data) and col0[1] and (sparse or (n == 2 and re.search(r'\d', data[0][1])))
    dated = sparse and any(c.strip() and DATE_ONLY.match(_cell(c)) and FULL_DATE.search(_cell(c)) for c in data[0][1:])
    if kv or dated or (head[0] and head[0] == head[1]) or any(_valueish(c) for c in data[0][1:]):
        labels = _labels(data)                # 左欄標題、右欄內容
        return (['項目', '內容'], labels) if len(labels) >= 2 else None
    body = data[1:]
    flat = head
    if any(not h for h in head[1:]):          # 合併儲存格：表頭先向右補齊（有下一層表頭才採用）
        last, ff = '', [head[0]]
        for h in head[1:]:                      # 第一欄不往右補（多半是直向合併的列名欄）
            last = h or last
            ff.append(last)
        head = ff
    depth = 1
    while body and depth < 4:                 # 多層表頭：下一列第一欄是空的（直向合併）且都是短的文字
        r = [_cell(c) for c in body[0]]
        headerish = any(r) and all(not c or (not (re.search(r'\d', c) and (NUMERIC.match(c) or DATE_ONLY.match(c)))
                                            and len(c) <= 20) for c in r)
        if not headerish or (r[0] and depth > 1) or (r[0] and not any(not c.strip() for c in data[0][1:])):
            break
        new, last = [], ''
        for i, (h, c) in enumerate(zip(head, r)):
            if i and head[i] != head[i - 1]:
                last = ''                       # 只在同一個上層欄位內向右補
            last = c or last
            new.append(h if not last or last == h else (f'{h} {last}' if h else last))
        head, body, depth = new, body[1:], depth + 1
    if depth == 1:
        head = flat
    if sum(1 for h in head if h) < 2 or any(len(h) > 60 for h in head):
        return None
    head = [h or '　' for h in head]
    if '項目' in head[0] or '／' in head[0]:
        labels = _labels(body)
        if labels:
            return head, labels
    return head, 3


def _pages_text(nums):
    nums = sorted(set(nums))
    if not nums:
        return ''
    runs, s = [], nums[0]
    for a, b in zip(nums, nums[1:] + [None]):
        if b != a + 1:
            runs.append(f'{s}' if s == a else f'{s}–{a}')
            if b is not None:
                s = b
    return '、'.join(runs)


# ── 一節的內容 ────────────────────────────────────────────
class Section:
    def __init__(self, title, page=None, implicit=False):
        self.title, self.implicit = title, implicit
        self.items, self.prev, self.seen, self.last_head = [], [], [], None
        self.pages, self.rotated = ([page] if page else []), []

    def page(self, p, rotated=False):
        if p and p not in self.pages:
            self.pages.append(p)
        if rotated and p:
            self.rotated.append(p)

    def heading(self, level, text):
        if re.search(r'[:：]', text):
            head, rest = re.split(r'[:：]', text, maxsplit=1)
        else:
            head, rest = text, ''
        head, rest = head.strip()[:60], rest.strip()
        if self.items and isinstance(self.items[-1], str) and self.items[-1][:2] in ('H3', 'H4'):
            self.items.append('P')
        self.items.append(f'H{level}:{head}')
        if rest and len(rest) <= 20 and rest.endswith('。'):
            self.items.append(f'G:去年填寫：{rest}')
        self.last_head, self.seen, self.prev = head, [], []

    def line(self, text, may_head=True):
        if may_head and is_head(text, SUB, 200):
            return self.heading(3, text)
        if may_head and is_head(text, ITEM, 30):
            return self.heading(4, text)
        self.prev.append(text)

    def table(self, data):
        spec = table_spec(data)
        prev, self.prev = self.prev[-3:], []
        if not spec:
            return
        head, rows = spec
        key = (len(head), head[0], head[1])
        if key in self.seen:
            return                                    # 跨頁續表（同一小標下欄數與前兩欄相同）
        cap = None
        for t in reversed(prev):
            n = norm(t)
            if '單位' in n or DATE_ONLY.match(n):
                continue
            if len(t) <= 30 and not re.search(r'[，,；;]', t) and not n.endswith(('如下', '如下:')) and not t.endswith('。'):
                cap = strip_no(t).rstrip('：:')
            break
        if not cap:
            cap = strip_no(self.last_head) if self.last_head else f'{strip_no(self.title)}表'
        unit = next((m.group(0) for t in reversed(prev) for m in [re.search(r'單位\s*[:：]\s*[^】]+', t)] if m), None)
        if unit:
            self.items.append(f'G:去年{unit.replace(":", "：").strip()}')
        self.items.append(T(cap, head, rows))
        self.seen.append(key)

    def finish(self):
        items = self.items
        if items and isinstance(items[-1], str) and items[-1][:2] in ('H3', 'H4'):
            items.append('P')
        lead = []
        if self.pages:
            lead.append(f'G:參考去年年報第 {_pages_text(self.pages)} 頁。')
        if not any(i == 'P' or isinstance(i, tuple) for i in items) and re.search(r'財務報(告|表)', self.title) \
                and len(self.pages) >= 5:
            return lead + [f'【{strip_no(self.title)}置入位置】']
        if 'P' not in items:
            items.append('P')
        return lead + items


def assemble(events):
    """events：('h1'|'h2'|'h3'|'h4', 文字)、('line', 文字, 可當小標)、('table', 資料)、('page', 頁碼, 橫式)。"""
    chapters, cur, page = [], None, None

    def close():
        if cur is not None:
            chapters[-1][1].append((cur.title, cur.finish()))

    for ev in events:
        k = ev[0]
        if k == 'page':
            page = ev[1]
            if cur is not None:
                cur.page(ev[1], ev[2])
        elif k == 'h1':
            close()
            chapters.append((ev[1], []))
            cur = Section(strip_no(ev[1]), page, implicit=True)   # 沒有節的章：整章當一節
        elif k == 'h2':
            if not chapters:
                chapters.append(('壹、未分章', []))
            if cur is not None and cur.implicit:
                cur = None                                       # 章與第一節之間的前言不要
            close()
            cur = Section(ev[1], page)
        elif cur is None:
            continue
        elif k in ('h3', 'h4'):
            cur.heading(int(k[1]), ev[1])
        elif k == 'line':
            cur.line(ev[1], ev[2])
        elif k == 'table':
            cur.table(ev[1])
    close()
    return chapters


# ── PDF ────────────────────────────────────────────────
class Line:
    __slots__ = ('page', 'top', 'x0', 'x1', 'text', 'size')

    def __init__(self, page, d):
        self.page, self.top, self.x0, self.x1 = page, d['top'], d['x0'], d['x1']
        self.text = d['text'].strip()
        self.size = statistics.median(c['size'] for c in d['chars']) if d['chars'] else 0


class VTable:
    """橫式頁的表格：bbox 與資料都已轉成直讀方向。"""
    def __init__(self, bbox, data):
        self.bbox, self.data = bbox, data

    def extract(self):
        return self.data


def _vchar(c, rot, W, H):
    """把旋轉 90° 的字換到「轉正後」的座標：(閱讀方向位置 x0, x1, 行位置 top, bottom)。"""
    if rot > 0:          # 由下往上讀，下一行在右邊
        return H - c['bottom'], H - c['top'], c['x0'], c['x1']
    return c['top'], c['bottom'], W - c['x1'], W - c['x0']   # 由上往下讀，下一行在左邊


def _vbox(bbox, rot, W, H):
    x0, top, x1, bottom = bbox
    if rot > 0:
        return (H - bottom, x0, H - top, x1)
    return (top, W - x1, bottom, W - x0)


def _group(vchars):
    """vchars：[(x0, x1, top, bottom, 字, 字級)] → [(top, x0, x1, 文字, 字級)]，依行排序。"""
    rows = []
    for v in sorted(vchars, key=lambda v: ((v[2] + v[3]) / 2, v[0])):
        mid = (v[2] + v[3]) / 2
        if rows and abs(mid - rows[-1][0]) <= max(v[5], 4) * 0.5:
            rows[-1][1].append(v)
        else:
            rows.append([mid, [v]])
    out = []
    for _, vs in rows:
        vs.sort(key=lambda v: v[0])
        text, last = '', None
        for v in vs:
            if last is not None and v[0] - last > v[5] * 0.3:
                text += ' '
            text += v[4]
            last = v[1]
        if text.strip():
            out.append((min(v[2] for v in vs), vs[0][0], vs[-1][1], text.strip(), statistics.median(v[5] for v in vs)))
    return out


def _bands(vals, tol=2):
    out = []
    for v in sorted(vals):
        if not out or v - out[-1] > tol:
            out.append(v)
    return out


def _band_of(bands, v):
    return min(range(len(bands)), key=lambda k: abs(bands[k] - v))


class Pdf:
    def __init__(self, path, max_pages=None):
        import pdfplumber
        self.pdf = pdfplumber.open(path)
        self.pages = self.pdf.pages
        if max_pages and len(self.pages) > max_pages:
            self.pdf.close()
            raise ValueError(f'PDF 有 {len(self.pages)} 頁，超過上限 {max_pages} 頁')
        self.lines, self.rot, self.vchars = [], {}, {}
        for i, p in enumerate(self.pages):
            chars = p.chars
            turned = [c for c in chars if abs(c['matrix'][1]) > 0.1]
            if chars and len(turned) > len(chars) / 2:
                # 橫式頁：文字旋轉 90°，換座標轉正後再分行
                rot = 1 if sum(1 if c['matrix'][1] > 0 else -1 for c in turned) > 0 else -1
                self.rot[i] = rot
                self.vchars[i] = [(*_vchar(c, rot, p.width, p.height), c['text'], c['size'])
                                  for c in turned if (c['matrix'][1] > 0) == (rot > 0)]
                self.lines.append([Line(i, {'top': t, 'x0': x0, 'x1': x1, 'text': tx, 'chars': [{'size': sz}]})
                                   for t, x0, x1, tx, sz in _group(self.vchars[i])])
                continue
            self.lines.append([Line(i, d) for d in p.extract_text_lines() if d['text'].strip()])
        sizes = [round(l.size * 2) / 2 for ls in self.lines for l in ls if l.page not in self.rot for _ in range(len(l.text))]
        if not sizes:
            raise ValueError('PDF 裡沒有文字（可能是掃描檔，請先做文字辨識）')
        self.body_size = statistics.mode(sizes)

    @property
    def rotated(self):
        return set(self.rot)

    def close(self):
        self.pdf.close()

    def tables(self, i):
        try:
            ts = self.pages[i].find_tables()
        except Exception:
            return []
        if i not in self.rot:
            return ts
        p, rot, out = self.pages[i], self.rot[i], []
        for t in ts:
            # 每格換成轉正後的框，依框的左上角排成列與欄；合併儲存格的文字放在左上角那格
            cells = [(_vbox(cb, rot, p.width, p.height)) for cb in t.cells]
            if not cells:
                continue
            ys, xs = _bands([c[1] for c in cells]), _bands([c[0] for c in cells])
            grid = [[''] * len(xs) for _ in ys]
            for vb in cells:
                inside = [v for v in self.vchars[i] if vb[0] - 1 <= (v[0] + v[1]) / 2 <= vb[2] + 1
                          and vb[1] - 1 <= (v[2] + v[3]) / 2 <= vb[3] + 1]
                grid[_band_of(ys, vb[1])][_band_of(xs, vb[0])] = '\n'.join(g[3] for g in _group(inside))
            out.append(VTable(_vbox(t.bbox, rot, p.width, p.height), grid))
        return out


def _level(title, x0, ch_x0):
    if CH.match(title) or APPX.match(title):
        return 1
    if SEC.match(title):
        return 2
    if SUB.match(title):
        return 3
    return 1 if ch_x0 is not None and x0 <= ch_x0 + 4 else 2


def parse_toc(doc):
    """回傳 (目錄頁索引集合, [{'level','title','page'}])；找不到目錄回傳 (set(), [])。"""
    start = next((i for i in range(min(10, len(doc.pages)))
                  if any(norm(l.text) in ('目錄', '目次') for l in doc.lines[i][:5])), None)
    if start is None:
        return set(), []
    first = next(k for k, l in enumerate(doc.lines[start]) if norm(l.text) in ('目錄', '目次'))
    pages, lines = {start}, list(doc.lines[start][first + 1:])
    for i in range(start + 1, min(start + 6, len(doc.pages))):
        ls = [l for l in doc.lines[i] if not FOOTER.match(l.text)]
        if not ls or sum(1 for l in ls if LEADER.search(l.text)) < len(ls) / 2:
            break
        pages.add(i)
        lines += ls
    entries, buf, buf_x0, ch_x0 = [], '', None, None

    def flush(text, x0, page):
        nonlocal ch_x0
        title = re.sub(r'\s+', ' ', text).strip()
        if title:
            lvl = _level(title, x0, ch_x0)
            if lvl == 1 and ch_x0 is None:
                ch_x0 = x0
            entries.append({'level': lvl, 'title': title, 'page': page})

    for l in lines:
        if FOOTER.match(l.text):
            continue
        t = l.text
        if buf and (CH.match(t) or SEC.match(t) or SUB.match(t) or APPX.match(t)):
            flush(buf, buf_x0, None)          # 上一行沒有頁碼就換了新條目
            buf = ''
        if not buf:
            buf_x0 = l.x0
        m = LEADER.search(t) or TRAIL_NO.search(t)
        if m:
            flush(buf + t[:m.start()], buf_x0, int(m.group(1)) if m.group(1) else None)
            buf = ''
        else:
            buf += t
    if buf:
        flush(buf, buf_x0, None)
    return pages, entries


def headings_by_font(doc, skip):
    """沒有目錄時：字級比內文大且有「壹、」「一、」編號的行當成章、節。"""
    out = []
    for ls in doc.lines:
        for l in ls:
            if l.page in skip or len(l.text) > 50:
                continue
            if (CH.match(l.text) or APPX.match(l.text)) and l.size >= doc.body_size + 2:
                out.append({'level': 1, 'title': l.text, 'page': None})
            elif SEC.match(l.text) and l.size >= doc.body_size + 1 and out:
                out.append({'level': 2, 'title': l.text, 'page': None})
    return out


def _matches(line, title):
    a, b = norm(line.text), norm(title)
    return bool(a and b) and (a == b or a.startswith(b) or (b.startswith(a) and len(a) >= min(8, len(b))))


def locate(doc, entries, skip):
    """依序在內文找每個條目的標題行。回傳 (行→條目, 頁碼位移)。"""
    flat = [l for ls in doc.lines for l in ls if l.page not in skip]
    cur, offset, hits = 0, None, {}
    for e in entries:
        e['line'] = None
        for strict in (True, False):
            for k in range(cur, len(flat)):
                l = flat[k]
                if strict and e['level'] < 3 and l.size < doc.body_size + 0.8:
                    continue
                if _matches(l, e['title']):
                    e['line'], cur, hits[id(l)] = l, k + 1, e
                    if offset is None and e['page'] is not None:
                        offset = l.page - e['page']
                    break
            if e['line']:
                break
    return hits, offset


def pdf_events(path, max_pages=None, **_):
    doc = Pdf(path, max_pages)
    try:
        toc_pages, entries = parse_toc(doc)
        toc = any(e['level'] == 1 for e in entries)
        if not toc:
            entries = headings_by_font(doc, toc_pages)
        if not any(e['level'] == 1 for e in entries):
            raise ValueError('PDF 裡找不到目錄，也辨識不出「壹、」「一、」等章節標題')
        hits, offset = locate(doc, entries, toc_pages)

        def printed(i):
            if offset is None:
                return i + 1
            return i - offset if i - offset >= 1 else None

        # 內文找不到的條目：用目錄頁碼放在該頁開頭
        at_page, missing = {}, []
        for e in entries:
            if e['line'] is None and e['level'] < 3:
                if e['page'] is not None and offset is not None:
                    at_page.setdefault(min(max(e['page'] + offset, 0), len(doc.pages) - 1), []).append(e)
                else:
                    missing.append(e['title'])
        events = []
        for i in range(len(doc.pages)):
            if i in toc_pages:
                continue
            events.append(('page', printed(i), i in doc.rotated))
            for e in at_page.get(i, []):
                events.append((f'h{e["level"]}', e['title']))
            tabs = doc.tables(i)
            boxes = [t.bbox for t in tabs]
            ls = [l for l in doc.lines[i] if not FOOTER.match(l.text)
                  and not any(b[1] - 2 <= l.top <= b[3] for b in boxes)]
            right = max((l.x1 for l in ls), default=0)
            stream = sorted([(l.top, 0, l) for l in ls] + [(t.bbox[1], 1, t) for t in tabs], key=lambda x: (x[0], x[1]))
            skip_next = False
            for k, (_, is_tab, obj) in enumerate(stream):
                if skip_next:
                    skip_next = False
                    continue
                if is_tab:
                    try:
                        events.append(('table', obj.extract()))
                    except Exception:
                        pass
                    continue
                e = hits.get(id(obj))
                if e:
                    events.append((f'h{e["level"]}', e['title']))
                    continue
                text, ok = obj.text, obj.size >= doc.body_size - 1
                nxt = stream[k + 1][2] if k + 1 < len(stream) and not stream[k + 1][1] else None
                if (ok and SUB.match(text) and not re.search(r'[:：。]', text) and obj.x1 >= right - 20 and nxt
                        and nxt.top - obj.top < obj.size * 2.2 and not (SUB.match(nxt.text) or ITEM.match(nxt.text))
                        and id(nxt) not in hits):
                    text, skip_next = text + nxt.text, True      # 換行的小標接回來
                events.append(('line', text, ok))
        meta = {'source': 'pdf', 'toc': toc, 'pages': len(doc.pages),
                'rotated_pages': sorted(p for p in (printed(i) for i in doc.rotated) if p is not None),
                'missing': missing}
        return events, meta
    finally:
        doc.close()


# ── Word ───────────────────────────────────────────────
def _style_level(p):
    name = (p.style.name if p.style is not None else '') or ''
    m = re.match(r'^(Heading|標題)\s*(\d)$', name, re.I)
    if m:
        return int(m.group(2))
    lvl = p._p.xpath('string(./w:pPr/w:outlineLvl/@w:val)')
    return int(lvl) + 1 if lvl.isdigit() and int(lvl) < 4 else None


def _emph(p, body_size):
    rs = [r for r in p.runs if r.text.strip()]
    if not rs:
        return False
    if all(r.bold or (r.bold is None and p.style is not None and p.style.font.bold) for r in rs):
        return True
    size = rs[0].font.size or (p.style.font.size if p.style is not None else None)
    return bool(size and body_size and size.pt >= body_size + 1)


def _table_data(tbl):
    out = []
    for r in tbl.rows:
        row, prev = [], None
        for c in r.cells:
            row.append('' if c._tc is prev else c.text)      # 水平合併的格子只留第一格
            prev = c._tc
        out.append(row)
    return out


def check_docx(path, max_unzipped_mb=None):
    """Word 檔是 zip：先檢查是不是有效的 zip，以及解壓後總大小（避免壓縮炸彈）。"""
    import zipfile
    try:
        with zipfile.ZipFile(path) as z:
            total = sum(i.file_size for i in z.infolist())
            if 'word/document.xml' not in z.namelist():
                raise ValueError('不是有效的 Word（.docx）檔')
    except zipfile.BadZipFile:
        raise ValueError('不是有效的 Word（.docx）檔')
    if max_unzipped_mb and total > max_unzipped_mb * 1024 * 1024:
        raise ValueError(f'Word 檔解壓後 {total // 1024 // 1024} MB，超過上限 {max_unzipped_mb} MB')


def docx_events(path, max_unzipped_mb=None, **_):
    check_docx(path, max_unzipped_mb)
    from docx import Document
    from docx.oxml.ns import qn
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    d = Document(path)
    blocks = []
    for el in d.element.body.iterchildren():
        if el.tag == qn('w:p'):
            p = Paragraph(el, d)
            text = p.text.strip()
            sname = (p.style.name if p.style is not None else '') or ''
            if text and not re.match(r'^(toc|目錄)\s*\d', sname, re.I) and not LEADER.search(text) \
                    and not re.search(r'\t\s*\d{1,3}$', p.text):
                blocks.append(('p', p, text))
        elif el.tag == qn('w:tbl'):
            blocks.append(('t', Table(el, d), None))
    sizes = [r.font.size.pt for _, p, _ in blocks if _ == 'p' for r in p.runs if r.font.size]
    body_size = statistics.mode(sizes) if sizes else None
    by_style = sum(1 for k, p, _ in blocks if k == 'p' and _style_level(p) == 1) >= 2
    any_emph = any(_emph(p, body_size) for k, p, _ in blocks if k == 'p')
    events, started = [], False
    for k, p, text in blocks:
        if k == 't':
            events.append(('table', _table_data(p)))
            continue
        lvl = _style_level(p)
        if by_style and lvl:
            if lvl == 1 and norm(text) in ('目錄', '目次'):
                continue
            started = started or lvl == 1
            events.append((f'h{min(lvl, 4)}', text))
            continue
        heady = not any_emph or _emph(p, body_size) or lvl is not None
        if not by_style and (is_head(text, CH, 40) or is_head(text, APPX, 40)) and heady:
            started = True
            events.append(('h1', text))
        elif not by_style and started and is_head(text, SEC, 60) and heady:
            events.append(('h2', text))
        else:
            events.append(('line', text, True))
    if not any(e[0] == 'h1' for e in events):
        raise ValueError('Word 檔裡找不到章標題（「標題 1」樣式或「壹、」編號）')
    return events, {'source': 'docx', 'toc': False, 'pages': None, 'rotated_pages': [], 'missing': []}


# ── 部門對應（參照股東會年報範本）────────────────────────────
@lru_cache(maxsize=1)
def _agm_base():
    from .template_import import parse
    try:
        return parse(BASE)
    except Exception:
        return []


def _best(title, cands):
    t = norm(strip_no(title))
    best, score = None, 0.0
    for key, c in cands:
        r = difflib.SequenceMatcher(None, t, norm(strip_no(c))).ratio()
        if r > score:
            best, score = key, r
    return best if score >= 0.6 else None


def depts(chapters):
    base = _agm_base()
    chs = [(c['title'].split('、')[0], c['title']) for c in base]
    secs = [(s['code'], s['title']) for c in base for s in c['sections']]
    out = []
    for title, ss in chapters:
        key = _best(title, chs)
        cd = AGM_DEPT.get(key) if key else None
        out.append((title, cd, [(st, AGM_DEPT.get(_best(st, secs) or '', cd), it) for st, it in ss]))
    return out


# ── 主流程 ────────────────────────────────────────────────
KINDS = {'.pdf': pdf_events, '.docx': docx_events}


def extract(path, **limits):
    """回傳 {'chapters': [(章, 部門, [(節, 部門, 項目)])], 'source', 'toc', 'pages', 'rotated_pages', 'missing'}
    limits：max_pages（PDF 頁數）、max_unzipped_mb（Word 解壓後大小）。"""
    path = Path(path)
    fn = KINDS.get(path.suffix.lower())
    if fn is None:
        raise ValueError('只支援 .pdf 與 .docx')
    events, meta = fn(path, **limits)
    chapters = assemble(events)
    if not any(ss for _, ss in chapters):
        raise ValueError('辨識不出章節')
    return {'chapters': depts(chapters), **meta}


def stats(res):
    secs = [s for _, _, ss in res['chapters'] for s in ss]
    items = [i for _, _, its in secs for i in its]
    return {'source': res['source'], 'chapters': len(res['chapters']), 'sections': len(secs),
            'tables': sum(1 for i in items if isinstance(i, tuple)),
            'subheadings': sum(1 for i in items if isinstance(i, str) and i[:2] in ('H3', 'H4')),
            'toc': res['toc'], 'pages': res['pages'], 'rotated_pages': res['rotated_pages'], 'missing': res['missing']}


def convert(src, docx_out, xlsx_out=None, **limits):
    """年報 PDF／Word → 範本 Word（＋章節對照清單 xlsx）。回傳 stats。"""
    res = extract(src, **limits)
    build(res['chapters'], docx_out)
    if xlsx_out:
        mapping_from(res['chapters'], xlsx_out)
    return stats(res)


class ConvertTimeout(Exception):
    pass


def _child(q, args, limits):
    try:
        q.put(('ok', convert(*args, **limits)))
    except ValueError as e:
        q.put(('value', str(e)))
    except Exception as e:                     # noqa: BLE001 — 傳回父程序顯示
        q.put(('error', f'{type(e).__name__}: {e}'))


def convert_isolated(src, docx_out, xlsx_out=None, timeout=180, **limits):
    """在獨立程序裡轉換：超過 timeout 秒就終止（不拖住伺服器），記憶體也隨程序釋放。
    轉換失敗丟 ValueError（訊息可給使用者看）、逾時丟 ConvertTimeout。"""
    import multiprocessing as mp, queue
    ctx = mp.get_context('spawn')
    q = ctx.Queue()
    p = ctx.Process(target=_child, args=(q, (str(src), str(docx_out), xlsx_out and str(xlsx_out)), limits), daemon=True)
    p.start()
    try:
        kind, val = q.get(timeout=timeout)
    except queue.Empty:
        raise ConvertTimeout(f'轉換超過 {timeout:g} 秒，已中止（檔案可能太大或格式太複雜）')
    finally:
        if p.is_alive():
            p.kill()
        p.join(5)
    if kind == 'ok':
        return val
    raise ValueError(val if kind == 'value' else f'無法讀取這個檔案：{val}')
