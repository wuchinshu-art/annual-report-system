"""兩個版本的差異：把 ProseMirror 文件攤平成「段落／標題／清單項／表格列」，逐段比對，改過的段再逐字標出差異。"""
from difflib import SequenceMatcher

MAX_CHARS = 5000          # 單段超過就不逐字比，整段標刪除＋新增


def _text(n):
    if n.get('type') == 'text':
        return n.get('text', '')
    if n.get('type') == 'hardBreak':
        return '\n'
    return ''.join(_text(c) for c in n.get('content', []))


def blocks(doc):
    """[(kind, text)]：kind = h2/h3/h4、p、li、row（表格一列，儲存格以 │ 分隔）、table（表格開始）、img（圖片）。"""
    out = []

    def walk(n, depth=0):
        t = n.get('type')
        if t == 'heading':
            out.append((f"h{n.get('attrs', {}).get('level', 2)}", _text(n)))
        elif t == 'paragraph':
            s = _text(n)
            if s.strip():
                out.append(('li' if depth else 'p', s))
        elif t == 'table':
            out.append(('table', f'表格（{len(n.get("content", []))} 列）'))
            for r in n.get('content', []):
                out.append(('row', ' │ '.join(_text(c).strip() for c in r.get('content', []))))
        elif t == 'image':
            a = n.get('attrs') or {}
            src = a.get('src') or ''
            out.append(('img', f"圖片：{a.get('alt') or '（未命名）'}（{src[-64:][:8]}）"))
        elif t in ('bulletList', 'orderedList'):
            for c in n.get('content', []):
                walk(c, depth + 1)
        else:
            for c in n.get('content', []):
                walk(c, depth)

    walk(doc)
    return out


def _chars(a, b):
    if len(a) + len(b) > MAX_CHARS:
        return [{'op': 'delete', 'text': a}, {'op': 'insert', 'text': b}]
    segs = []
    for op, i1, i2, j1, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == 'equal':
            segs.append({'op': 'equal', 'text': a[i1:i2]})
        else:
            if i2 > i1:
                segs.append({'op': 'delete', 'text': a[i1:i2]})
            if j2 > j1:
                segs.append({'op': 'insert', 'text': b[j1:j2]})
    return segs


def diff(doc_a, doc_b):
    """回傳 {'lines': [...], 'stats': {...}}。每行 op = equal / delete / insert / change；change 帶逐字的 segs。"""
    a, b = blocks(doc_a), blocks(doc_b)
    key = lambda x: f'{x[0]}\x00{x[1]}'
    lines, st = [], {'insert': 0, 'delete': 0, 'change': 0}
    for op, i1, i2, j1, j2 in SequenceMatcher(None, [key(x) for x in a], [key(x) for x in b], autojunk=False).get_opcodes():
        if op == 'equal':
            lines += [{'op': 'equal', 'kind': k, 'text': t} for k, t in a[i1:i2]]
            continue
        old, new = a[i1:i2], b[j1:j2]
        # 同位置、同種類、夠像的段視為「修改」，逐字標示；其餘是刪除／新增
        n = min(len(old), len(new)) if op == 'replace' else 0
        for k in range(n):
            (ka, ta), (kb, tb) = old[k], new[k]
            if ka == kb or {ka, kb} <= {'p', 'li', 'h2', 'h3', 'h4'}:
                if SequenceMatcher(None, ta, tb, autojunk=False).ratio() >= 0.3 or len(old) == len(new) == 1:
                    lines.append({'op': 'change', 'kind': kb, 'segs': _chars(ta, tb)})
                    st['change'] += 1
                    continue
            lines.append({'op': 'delete', 'kind': ka, 'text': ta})
            lines.append({'op': 'insert', 'kind': kb, 'text': tb})
            st['delete'] += 1
            st['insert'] += 1
        for k, t in old[n:]:
            lines.append({'op': 'delete', 'kind': k, 'text': t})
            st['delete'] += 1
        for k, t in new[n:]:
            lines.append({'op': 'insert', 'kind': k, 'text': t})
            st['insert'] += 1
    return {'lines': lines, 'stats': st}
