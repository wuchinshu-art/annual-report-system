"""建立測試資料：測試帳號、兩本測試報告（指派各節撰稿人並填入測試內容）。

  #A【測試】2026 年內部年度報告   類型 internal，範本「內部年度報告」
  #B【測試】2027 年股東會年報     類型 agm_test（測試專用，不佔正式股東會年報的年度），範本「股東會年報」

用法（在 backend/ 下執行；不需要先啟動伺服器，直接寫 data/app.db）：
  python -m scripts.seed_test_data                         # 兩本都建
  python -m scripts.seed_test_data --only internal         # 只建內部年度報告
  python -m scripts.seed_test_data --agm-source ~/114年年報.pdf   # 股東會年報範本改由去年年報 PDF／Word 轉換
  python -m scripts.seed_test_data --approvals             # 另外在股東會年報跑一輪簽核（核可、退回、加簽、代理、待簽）

- 透過系統 API（FastAPI TestClient，在本程序內呼叫）操作，權限檢查與稽核紀錄都和網頁操作一樣。
- 用開發用假登入（AUTH_DEV=1）代各帳號登入，所以 APP_ENV=production 時會拒絕執行。需要 dev 套件 httpx。
- 可以重複執行：已存在的帳號、範本、報告沿用；只填還沒寫過（第 1 版）的節。
  已改成系統密碼的撰稿人（無法代為登入）負責的節，由專案經理 testpm 代填。
- 內容都標「（測試資料）」或「（測試）」，數字是固定亂數種子產生的。
"""
import argparse, copy, os, random, re, sys, warnings
from pathlib import Path

warnings.filterwarnings('ignore', message='Using `httpx`')   # starlette TestClient 的提醒，與本腳本無關

os.environ.setdefault('AUTH_DEV', '1')
os.environ.setdefault('ADMIN_ACCOUNTS', 'admin')

TPL = Path(__file__).resolve().parents[2] / 'templates'
PM = ('testpm', '測試專案經理')
USERS = {  # 部門 → (帳號, 姓名)
    '總經理室': ('test.ceo', '王總經理（測試）'), '管理部': ('test.admin-dept', '林管理（測試）'),
    '經營企劃部': ('test.planning', '陳企劃（測試）'), '業務部': ('test.sales', '張業務（測試）'),
    '研發部': ('test.rd', '李研發（測試）'), '生產部': ('test.production', '黃生產（測試）'),
    '採購部': ('test.purchasing', '吳採購（測試）'), '財會部': ('test.finance', '劉財會（測試）'),
    '人資部': ('test.hr', '蔡人資（測試）'), '風險管理單位': ('test.risk', '楊風管（測試）'),
    '稽核室': ('test.audit', '許稽核（測試）'), '法務部': ('test.legal', '鄭法務（測試）'),
    '資訊部': ('test.it', '謝資訊（測試）'), '董事長室': ('test.chairman', '周董事長室（測試）'),
    '股務單位': ('test.stock', '何股務（測試）'), '公司治理主管': ('test.governance', '羅治理（測試）'),
    '環安部': ('test.ehs', '高環安（測試）'),
}
FALLBACK_DEPT = '財會部'
REVIEWERS = {  # 報告 → (預設審稿人, {部門: 審稿人})；審稿人不與撰稿人同一人
    'internal': ('test.ceo', {'財會部': 'test.audit', '總經理室': 'test.planning'}),
    'agm': ('test.governance', {'財會部': 'test.audit', '公司治理主管': 'test.legal'}),
}

REPORTS = {
    'internal': {'type': 'internal', 'year': 2026, 'title': '【測試】2026 年內部年度報告', 'due': '2027-01-31',
                 'section_due': '2027-01-15', 'template': ('內部年度報告（一般公司版）', '內部年度報告範本.docx', '內部年度報告章節對照清單.xlsx')},
    'agm': {'type': 'agm_test', 'year': 2027, 'title': '【測試】2027 年股東會年報', 'due': '2027-04-30',
            'section_due': '2027-03-31', 'template': ('股東會年報（測試）', '年報範本.docx', '章節對照清單.xlsx')},
}
AGM_TEST_TYPE = {'code': 'agm_test', 'name': '股東會年報（測試）', 'description': '測試用；結構同股東會年報，不影響正式的股東會年報年度'}

# ── 測試內容 ─────────────────────────────────────────────
TEXT = {  # (報告, 節代碼) → 依序填入該節的「【請填寫】」
 ('internal', '1.1'): ['2026 年全球需求逐步回溫，本公司全年營收新臺幣 52.8 億元，較上年度成長 12.4%，營業利益率 11.2%，創近五年新高。主要成長來自新產品線放量與東南亞市場拓展；同時完成新廠第一期擴建，產能提升 18%。展望 2027 年，將以「深化核心產品、拓展海外市場、推動數位轉型」為三大主軸，目標營收成長 10% 以上。（測試資料）'],
 ('internal', '2.1'): ['本公司成立於 1998 年，實收資本額新臺幣 12 億元，主要從事工業用感測模組與控制系統之研發、製造與銷售，於台北、新竹、台中設有營運據點，並於越南設立生產基地。（測試資料）',
                       '2026 年 7 月將原「業務部」拆分為「國內業務部」與「海外業務部」，並新設「永續辦公室」直屬總經理，以因應客戶 ESG 要求。（測試資料）'],
 ('internal', '3.1'): ['主要客戶集中於工具機與半導體設備產業，前十大客戶占營收 58%，較上年度下降 4 個百分點，客戶集中風險改善；東南亞市場營收成長 35%，為成長最快區域。（測試資料）'],
 ('internal', '3.2'): ['本年度推出新一代低功耗感測模組 S-300 系列，上市半年即占營收 8%；新取得國內外專利 14 件，另有 9 件申請中。（測試資料）'],
 ('internal', '3.3'): ['本年度客訴件數 23 件，較上年度減少 30%，平均結案天數由 12 天縮短為 7 天；完成 ISO 9001:2015 換證稽核，無主要缺失。（測試資料）'],
 ('internal', '3.4'): ['主要原物料（電子零件、鋁材）價格於上半年上漲約 6%，下半年回穩。本年度導入雙來源採購策略，關鍵料件皆有兩家以上合格供應商，並透過議價與集中採購節省成本約 3,200 萬元。（測試資料）'],
 ('internal', '4.1'): ['營收與毛利同步成長，主要受惠於高毛利新產品占比提高；營業費用增加主因為研發人力擴編。（測試資料）'],
 ('internal', '4.2'): ['負債比率維持在 40% 以下，流動比率健全；營業活動現金流入足以支應本年度資本支出。（測試資料）'],
 ('internal', '4.3'): ['營業收入達成預算 104%；營業費用略超出預算，主因為研發專案提前投入，已於第四季控管。（測試資料）'],
 ('internal', '5.1'): ['年度目標：營收成長 10%、新客戶 15 家。主要成果：營收成長 12.4%，新增客戶 18 家，其中海外 11 家。未達成事項：日本市場拓展進度落後，已調整代理商策略。下年度重點：深耕東南亞、啟動歐洲市場布局。（測試資料）'],
 ('internal', '5.2'): ['年度目標：完成 3 項新產品開發。主要成果：S-300 系列量產上市，S-400 完成工程驗證；專利新增 14 件。下年度重點：AI 邊緣運算模組開發。（測試資料）'],
 ('internal', '5.3'): ['年度目標：良率 97%、交期達成率 95%。主要成果：良率 97.6%、交期達成率 96.2%；新廠第一期擴建如期完工。下年度重點：導入智慧製造排程系統。（測試資料）'],
 ('internal', '5.4'): ['人資：完成職能盤點與新版績效制度；財會：月結天數由 8 天縮短為 5 天；資訊：完成 ERP 升級與異地備援演練；總務：辦公室節能改善，用電量下降 7%。（測試資料）'],
 ('internal', '6.1'): ['員工總數較上年度增加 45 人，主要為研發與海外業務人員；離職率下降至 8.2%，優於產業平均。（測試資料）'],
 ('internal', '6.2'): ['本年度招募新進人員 82 人，關鍵職缺平均補實天數 38 天；推動「主管培育計畫」，共 24 位儲備主管完成訓練。（測試資料）'],
 ('internal', '6.3'): ['新版績效制度改採 OKR 與年度考核並行；本年度整體調薪 4.5%，並發放員工酬勞新臺幣 1.2 億元。（測試資料）'],
 ('internal', '7.3'): ['本年度因應個人資料保護法修正，完成全公司個資盤點與作業程序更新；無重大訴訟或主管機關處分事件。（測試資料）'],
 ('internal', '7.4'): ['本年度共偵測並阻擋資安事件 1,240 件，無造成營運中斷之重大事件；完成兩次社交工程演練，點擊率由 9% 降至 3%；通過 ISO 27001 重新驗證。（測試資料）'],
 ('internal', '8.1'): ['2027 年經營方針為「深化核心、拓展海外、數位轉型」：營收目標成長 10%、營業利益率 12%；海外營收占比提高至 45%；完成智慧製造第一階段導入。（測試資料）'],
 ('agm', '1.1'): ['各位股東女士、先生：2026 年全球半導體市場在 AI 應用帶動下持續成長，本公司全年合併營業收入新臺幣 46.2 億元，較上年度成長 14.4%；'
                  '下半年起產品組合優化與成本控管奏效，第四季單季轉虧為盈，全年合併稅後淨損較上年度明顯收斂。（測試資料）',
                  '展望 2027 年，本公司將聚焦 AI 終端記憶體、車用規格產品與異質整合三大方向，持續強化研發與客戶合作，力求全年獲利。'
                  '感謝各位股東長期支持。董事長 ＯＯＯ（測試資料）'],
}
SUB = {  # 沒有指定文字時，依前一個小標的關鍵字給內容
 '無此情形': '本年度無此情形。（測試資料）',
 '政策': '本公司依相關法令及公司章程訂定政策，經董事會通過後實施，並每年檢討修訂。（測試資料）',
 '職責': '依組織規程辦理，定期向董事會報告執行情形。（測試資料）',
 '福利': '提供員工團體保險、健康檢查、員工旅遊補助、婚喪喜慶補助、員工持股信託等福利措施。（測試資料）',
 '退休': '依勞工退休金條例按月提撥 6% 至個人退休金專戶；舊制員工依勞動基準法提撥退休準備金。（測試資料）',
 '訓練': '本年度辦理內外部訓練 126 班次，受訓 2,140 人次，總時數 9,860 小時。（測試資料）',
 '資通安全': '設置資訊安全委員會，由總經理擔任召集人，每年向董事會報告；本年度未發生重大資安事件。（測試資料）',
 '市場': '本公司產品主要銷售至亞洲地區，客戶涵蓋消費性電子、工業控制與車用電子產業。（測試資料）',
 '產業': '受 AI 終端與邊緣運算需求帶動，利基型記憶體市場供需趨緊，價格自下半年起回升。（測試資料）',
 '研發': '本年度研發費用占營收 18.5%，新增專利 36 件，完成兩項新產品設計定案。（測試資料）',
 '風險': '本公司定期評估相關風險，並由風險管理委員會監督因應措施之執行。（測試資料）',
 '利率': '本公司借款以固定利率為主，利率變動對損益影響有限。（測試資料）',
 '匯率': '以美元計價之進銷貨可自然避險，並視情況承作遠期外匯。（測試資料）',
 '通貨膨脹': '持續監控原物料價格，透過長期合約與多元供應來源降低影響。（測試資料）',
 '投資': '轉投資以本業相關之上下游及策略合作為主，並定期評估績效。（測試資料）',
 '內部控制': '本公司內部控制制度之設計及執行有效，已出具內部控制制度聲明書。（測試資料）',
 '決議': '相關決議均已依規定執行並公告。（測試資料）',
}
DEFAULT = '{h}：本年度相關情形說明如下，內容為測試資料，用來驗證撰寫、版本與匯出流程。（測試資料）'
NOTE = '註：資料期間為 2026 年 1 月 1 日至 12 月 31 日；金額單位為新臺幣千元。（測試資料）'

ROWS = {  # 空白列的表格（依表格標題）：整列資料
 '年度大事紀': [['2 月', '新廠動土', '新廠第一期擴建工程開工'], ['5 月', 'S-300 上市', '新一代低功耗感測模組正式量產'],
             ['7 月', '組織調整', '業務部拆分為國內、海外業務部'], ['11 月', 'ISO 27001 重新驗證', '資訊安全管理系統通過驗證']],
 '年度 KPI 達成情形': [['營收成長率', '10%', '12.4%', '124%', '新產品放量'], ['營業利益率', '10%', '11.2%', '112%', ''],
                   ['新客戶數', '15 家', '18 家', '120%', ''], ['良率', '97%', '97.6%', '101%', ''], ['員工離職率', '≤ 9%', '8.2%', '達成', '']],
 '營收分析（依產品／服務別）': [['感測模組', '2,850,000', '2,480,000', '14.9%', '54.0%'], ['控制系統', '1,620,000', '1,510,000', '7.3%', '30.7%'],
                       ['維修服務', '520,000', '470,000', '10.6%', '9.8%'], ['其他', '290,000', '238,000', '21.8%', '5.5%']],
 '營收分析（依地區別）': [['台灣', '2,640,000', '2,520,000', '4.8%', '50.0%'], ['中國大陸', '1,060,000', '1,000,000', '6.0%', '20.1%'],
                   ['東南亞', '1,110,000', '822,000', '35.0%', '21.0%'], ['其他', '470,000', '356,000', '32.0%', '8.9%']],
 '研發專案執行情形': [['S-400 感測模組', '低功耗、高精度', '工程驗證完成', '42,000', '2027 年上市'],
                 ['AI 邊緣運算模組', '設備預知保養', '原型開發', '28,000', '開拓新應用市場'],
                 ['製程自動化', '降低人工檢測', '已導入產線', '15,000', '良率提升 0.8%']],
 '重大資本支出': [['新廠第一期擴建', '680,000', '自有資金及銀行借款', '產能提升 18%'],
              ['自動化檢測設備', '120,000', '自有資金', '人力節省 20 人'], ['ERP 系統升級', '35,000', '自有資金', '月結天數縮短 3 天']],
 '稽核缺失改善追蹤': [['採購循環', '部分請購單未經授權主管核准', '系統加入簽核控管', '已改善'],
                 ['資訊安全', '離職人員帳號未即時停用', '人資與資訊系統串接自動停用', '已改善'],
                 ['存貨管理', '呆滯料未定期評估', '每季提報呆滯料清單', '改善中']],
 '下年度重點專案': [['歐洲市場布局', '設立德國據點', '海外業務部', '2027 Q3', '25,000'],
                ['智慧製造排程', '交期達成率 98%', '生產部', '2027 Q4', '30,000'],
                ['AI 邊緣運算模組上市', '營收 2 億元', '研發部', '2027 Q4', '45,000'],
                ['ESG 資訊揭露', '發行首份永續報告書', '永續辦公室', '2027 Q2', '5,000']],
}
NAMES = ['王大明', '李小華', '陳志強', '林美玲', '張建國', '黃淑芬', '吳俊傑', '劉怡君']
TITLES = ['董事長', '董事', '董事', '獨立董事', '獨立董事', '總經理', '副總經理', '協理']


def _txt(s):
    return [{'type': 'text', 'text': s}] if s else []


def _plain(n):
    return ''.join(x.get('text', '') for x in n.get('content', []) if x.get('type') == 'text')


def _cells(row):
    return [''.join(t.get('text', '') for p in c['content'] for t in p.get('content', [])) for c in row['content']]


def value(h, r, label=''):
    """依欄名給一個看起來合理的測試值。"""
    i = r % len(NAMES)
    if re.search(r'^(上年度|預算數|本年度實際|本年度|實際數|下年度預算)$', h) or (label and re.search(r'本年度|上年度|^1\d\d ?年', h)):
        if '率' in label or label.endswith('比率'):
            return f'{random.uniform(1.2, 9.5) if "離職" in label else random.uniform(40, 99):.1f}%'
        return f'{random.randint(20, 900) * 1000:,}'
    if h in ('影響程度', '風險等級', '機會等級'):
        return random.choice(['高', '中', '低'])
    if '職稱' in h or '身分別' in h:
        return TITLES[i]
    if '姓名' in h:
        return NAMES[i] + '（測試）'
    if '性別' in h:
        return '男' if i % 2 == 0 else '女'
    if re.search(r'日期|期間|日$', h) and '次數' not in h:
        return f'2025/{random.randint(1, 12)}/{random.randint(1, 28)}'
    if re.search(r'(^| )是$', h):
        return '✓'
    if re.search(r'(^| )否$', h):
        return ''
    if re.search(r'比率|比例|%|率', h):
        return f'{random.uniform(0.1, 15):.2f}%'
    if re.search(r'次數|家數|人數|期別|次別|屆次|開課數|受訓人次', h):
        return str(random.randint(1, 60))
    if re.search(r'股數|金額|酬金|薪資|公費|費用|報酬|退休金|酬勞|獎金|營收|價格|元|小計|合計|總額|差異|增減|時數|年度|年$|月31日', h):
        return f'{random.randint(1, 900) * 1000:,}'
    if re.search(r'經（學）歷|學歷', h):
        return 'ＯＯ大學 電機工程碩士（測試）'
    if re.search(r'兼任|職務', h):
        return '本公司董事（測試）'
    if re.search(r'負責單位|部門', h):
        return random.choice(['總經理室', '財會部', '法務部', '資訊部'])
    if re.search(r'名稱|公司別|事業|當事人', h):
        return f'ＯＯ股份有限公司（測試 {r + 1}）'
    if '關係' in h:
        return '無'
    if '備註' in h:
        return '－'
    return '（測試）依相關規定辦理'


def fill_table(title, t):
    hdr, *rows = t['content']
    heads = _cells(hdr)
    preset = ROWS.get(title)
    for ri, row in enumerate(rows):
        label = _cells(row)[0]
        if preset:
            vals = preset[ri] if ri < len(preset) else [''] * len(heads)
        elif heads == ['項目', '內容']:
            vals = [label, f'（測試）{label}相關資料']
        else:
            vals = [label or value(heads[0], ri)] + [value(h, ri, label) for h in heads[1:]]
        for c, v in zip(row['content'], vals):
            c['content'] = [{'type': 'paragraph', 'content': _txt(v)}]


def fill(kind, code, doc):
    """把範本內容的「【請填寫】」、空白表格與註換成測試內容。"""
    doc = copy.deepcopy(doc)
    texts = list(TEXT.get((kind, code), []))
    head = title = None
    out = []
    for n in doc['content']:
        t = _plain(n)
        if n['type'] == 'heading':
            head = t
        if n['type'] == 'paragraph' and (n.get('attrs') or {}).get('style') == '表格標題':
            title = t
        if n['type'] == 'table':
            fill_table(title, n)
        elif n['type'] == 'paragraph' and t == '【請填寫】':
            if texts:
                s = texts.pop(0)
            else:
                h = head or ''
                s = next((v for k, v in SUB.items() if k in h), None) or \
                    DEFAULT.format(h=re.sub(r'^[（(][^）)]+[）)]\s*|^\d+\.\s*', '', h) or '本節')
            n = {'type': 'paragraph', 'content': _txt(s)}
        elif n['type'] == 'paragraph' and t.startswith('註：【請填寫'):
            n = {**n, 'content': _txt(NOTE)}
        out.append(n)
    doc['content'] = out
    return doc


# ── 透過 API 操作 ────────────────────────────────────────
class Api:
    def __init__(self, app, account):
        from fastapi.testclient import TestClient
        self.c, self.account = TestClient(app), account
        r = self.c.post('/api/auth/login', json={'account': account})
        self.ok = r.status_code == 200

    def __call__(self, method, path, body=None, files=None, data=None, ok=(200, 201, 204)):
        r = self.c.request(method, '/api' + path, json=body, files=files, data=data)
        if r.status_code not in ok:
            raise SystemExit(f'{self.account} {method} {path} → {r.status_code} {r.text[:300]}')
        return r.json() if r.content and 'json' in r.headers.get('content-type', '') else None


def ensure_users(admin):
    have = {u['account']: u for u in admin('GET', '/users')}
    for acct, name, dept, roles in [(PM[0], PM[1], None, ['pm'])] + [(a, n, d, []) for d, (a, n) in USERS.items()]:
        u = have.get(acct)
        if not u:
            admin('POST', '/users', {'account': acct, 'name': name, 'dept_code': dept, 'roles': roles})
            print('  建立帳號', acct, name, dept or '')
        elif 'pm' in roles and 'pm' not in u['roles']:
            admin('PUT', f'/users/{acct}', {'roles': sorted(set(u['roles']) | {'pm'})})
        elif not u['active'] or u['has_password']:
            print(f'  注意：{acct} {"是停用狀態" if not u["active"] else "已設系統密碼"}，它負責的節由 {PM[0]} 代填')


def ensure_template(admin, cfg, agm_source):
    rtype, (name, docx, xlsx) = cfg['type'], cfg['template']
    if rtype == AGM_TEST_TYPE['code'] and not any(t['code'] == rtype for t in admin('GET', '/report-types')):
        admin('POST', '/report-types', AGM_TEST_TYPE)
        print('  建立報告類型', rtype, AGM_TEST_TYPE['name'])
    ts = [t for t in admin('GET', '/templates') if t['report_type'] == rtype and t['active']]
    if ts:
        return max(ts, key=lambda t: t['id'])
    if rtype == 'agm_test' and agm_source:
        src = Path(agm_source).expanduser()
        with src.open('rb') as f:
            t = admin('POST', '/templates/convert', data={'name': f'{name}（由 {src.name} 轉換）', 'report_type': rtype},
                      files={'file': (src.name, f)})
    else:
        with (TPL / docx).open('rb') as d, (TPL / xlsx).open('rb') as x:
            t = admin('POST', '/templates/import', data={'name': name, 'report_type': rtype},
                      files={'docx': (docx, d), 'xlsx': (xlsx, x)})
    print(f'  匯入範本 #{t["id"]} {t["name"]}：{t["counts"]}')
    return t


def seed_report(app, admin, pm, kind, cfg, agm_source):
    print(f'■ {cfg["title"]}')
    tpl = ensure_template(admin, cfg, agm_source)
    rep = next((r for r in pm('GET', '/reports') if r['report_type'] == cfg['type'] and r['year'] == cfg['year']), None)
    if rep:
        print(f'  沿用報告 #{rep["id"]} {rep["title"]}')
    else:
        rep = admin('POST', '/reports', {'template_id': tpl['id'], 'year': cfg['year'], 'title': cfg['title'],
                                         'owner': PM[0], 'due_date': cfg['due']})
        print(f'  建立報告 #{rep["id"]}（範本 #{tpl["id"]}）')
    rep = pm('GET', f'/reports/{rep["id"]}')
    # 停用或已設系統密碼的帳號不代登入（避免累計登入失敗而鎖定），由專案經理代填
    active = {u['account'] for u in admin('GET', '/users') if u['active'] and not u['has_password']}
    sessions, filled, by_pm = {PM[0]: pm}, 0, []
    for ch in rep['chapters']:
        for s in ch['sections']:
            writer = USERS.get(s['dept_code'] or '', USERS[FALLBACK_DEPT])[0]
            if s['writer'] != writer:
                pm('PUT', f"/sections/{s['id']}/assign", {'writer': writer, 'due_date': cfg['section_due']})
            if not s['reviewer']:
                default, by_dept = REVIEWERS[kind]
                pm('PUT', f"/sections/{s['id']}/assign", {'reviewer': by_dept.get(s['dept_code'] or '', default)})
            if s['kind'] == 'upload' or s['current_ver'] > 1:
                continue
            if writer not in sessions:
                api = Api(app, writer) if writer in active else None
                sessions[writer] = api if api and api.ok else None
            call = sessions[writer] or pm
            if call is pm and writer != PM[0]:
                by_pm.append(s['code'])
            cur = call('GET', f"/sections/{s['id']}")
            call('PUT', f"/sections/{s['id']}/content",
                 {'base_ver': cur['current_ver'], 'content': fill(kind, s['code'], cur['content']), 'milestone': 'manual'})
            filled += 1
    n = sum(len(c['sections']) for c in rep['chapters'])
    print(f'  {len(rep["chapters"])} 章、{n} 節已指派撰稿人與審稿人；本次填入 {filled} 節' +
          (f'（{"、".join(by_pm)} 的撰稿人無法代為登入，由 {PM[0]} 代填）' if by_pm else ''))
    return rep['id']


def seed_approvals(app, pm, rid):
    """在報告 rid 跑一輪簽核，留下各種狀態給畫面看；已經有簽核紀錄的節不再跑。"""
    from datetime import date
    print('■ 簽核流程')
    secs = {s['code']: s for c in pm('GET', f'/reports/{rid}')['chapters'] for s in c['sections']}
    who = {}

    def as_(acct):
        if acct not in who:
            who[acct] = Api(app, acct)
            if not who[acct].ok:
                raise SystemExit(f'{acct} 登不進去（停用或已設系統密碼），無法跑簽核示範')
        return who[acct]

    def run(code, label, steps):
        s = secs.get(code)
        if not s:
            return print(f'  {code} 不存在，略過')
        if pm('GET', f"/sections/{s['id']}/approvals"):
            return print(f'  {code} 已有簽核紀錄，略過')
        for acct, action, body in steps:
            as_(acct)('POST', f"/sections/{s['id']}/{action}", body)
        st = pm('GET', f"/sections/{s['id']}?meta_only=true")
        at = st['approval'] and f"，目前在 {st['approval']['assignee_name']}"
        print(f"  {code} {s['title']}：{label} → {st['status']}{at or ''}")
        return s

    def w(code):
        return secs[code]['writer']

    def rv(code):
        return secs[code]['reviewer']

    # 1. 一路核可
    run('1.1', '送審 → 審稿人核可 → 專案經理核可',
        [(w('1.1'), 'submit', {'comment': '致股東報告書初稿，請審閱'}), (rv('1.1'), 'approve', {'comment': '內容完整'}),
         (PM[0], 'approve', {'comment': '同意'})])
    # 2. 退回 → 修改 → 再送 → 核可
    s = secs.get('4.4')
    if s and not pm('GET', f"/sections/{s['id']}/approvals"):
        run('4.4', '送審 → 審稿人退回',
            [(w('4.4'), 'submit', {}), (rv('4.4'), 'return', {'comment': '請補上今年溫室氣體排放量與去年比較（測試）'})])
        writer = as_(w('4.4'))
        cur = writer('GET', f"/sections/{s['id']}")
        cur['content']['content'].append({'type': 'paragraph', 'content': [{'type': 'text',
                                          'text': '依審稿意見補充：本年度溫室氣體排放量較去年減少 4.2%。（測試資料）'}]})
        writer('PUT', f"/sections/{s['id']}/content", {'base_ver': cur['current_ver'], 'content': cur['content'], 'milestone': 'manual'})
        writer('POST', f"/sections/{s['id']}/submit", {'comment': '已依意見補充'})
        as_(rv('4.4'))('POST', f"/sections/{s['id']}/approve", {'comment': '已補充，同意'})
        pm('POST', f"/sections/{s['id']}/approve", {})
        print(f"  4.4 {s['title']}：修改後再送審 → 審稿人核可 → 專案經理核可 → approved")
    # 3. 加簽：審稿人請法務先看，之後回到審稿人，再到專案經理（停在專案經理待簽）
    run('5.1', '送審 → 審稿人加簽法務 → 法務核可 → 審稿人核可',
        [(w('5.1'), 'submit', {}), (rv('5.1'), 'extra', {'account': 'test.legal', 'comment': '請法務確認重大訴訟揭露'}),
         ('test.legal', 'approve', {'comment': '揭露適當'}), (rv('5.1'), 'approve', {})])
    # 4. 代理：審稿人今天請假，由法務代簽（停在專案經理待簽）；示範完取消代理設定
    s = secs.get('2.1')
    if s and not pm('GET', f"/sections/{s['id']}/approvals"):
        today = date.today().isoformat()
        p = as_(rv('2.1'))('POST', '/proxies', {'proxy_account': 'test.legal', 'start_date': today, 'end_date': today})
        run('2.1', f'送審 → test.legal 代理 {rv("2.1")} 核可',
            [(w('2.1'), 'submit', {}), ('test.legal', 'approve', {'comment': '代理核可'})])
        as_(rv('2.1'))('DELETE', f"/proxies/{p['id']}")
    # 5. 留在審稿人待簽
    run('4.6', '送審（留在審稿人待簽）', [(w('4.6'), 'submit', {'comment': '資安章節請審'})])


def main(argv=None):
    ap = argparse.ArgumentParser(description='建立測試帳號與測試報告')
    ap.add_argument('--only', choices=list(REPORTS), help='只建其中一本')
    ap.add_argument('--agm-source', help='股東會年報範本改由這份去年年報（.pdf／.docx）轉換；預設用 templates/年報範本.docx')
    ap.add_argument('--admin', default='admin', help='用哪個 admin 帳號操作（預設 admin）')
    ap.add_argument('--approvals', action='store_true', help='在股東會年報跑一輪簽核（核可、退回、加簽、代理、待簽）')
    a = ap.parse_args(argv)
    random.seed(2027)
    from app import config
    if not config.AUTH_DEV:
        raise SystemExit('需要 AUTH_DEV=1（開發用假登入）才能代各帳號登入')
    from app.main import app
    from fastapi.testclient import TestClient
    with TestClient(app):                                   # 啟動時跑 migration
        admin = Api(app, a.admin)
        if not admin.ok:
            raise SystemExit(f'{a.admin} 登不進去：請確認它在 ADMIN_ACCOUNTS 或已是 admin')
        print('■ 測試帳號')
        ensure_users(admin)
        pm = Api(app, PM[0])
        if not pm.ok:
            raise SystemExit(f'{PM[0]} 登不進去（可能已設系統密碼或停用）')
        kinds = [k for k in REPORTS if not a.only or a.only == k]
        ids = [seed_report(app, admin, pm, k, REPORTS[k], a.agm_source) for k in kinds]
        if a.approvals and 'agm' in kinds:
            seed_approvals(app, pm, ids[kinds.index('agm')])
    print('完成。用', PM[0], '登入可看到報告', '、'.join(f'#{i}' for i in ids))
    return ids


if __name__ == '__main__':
    main(sys.argv[1:])
