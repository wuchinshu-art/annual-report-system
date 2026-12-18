"""權限：全部判斷集中在 can()；API 用同一個函式產生回傳的 can 欄位。"""


def can(u, action, report=None, section=None):
    admin, acct = 'admin' in u['roles'], u['account']
    owner = report is not None and report['owner'] == acct
    assigned = section is not None and acct in (section.get('writer'), section.get('reviewer'))
    match action:
        case 'admin':                     # 使用者、角色、範本、稽核
            return admin
        case 'report.create':
            return admin or 'pm' in u['roles']
        case 'report.view':               # 報告結構與各節狀態
            return admin or owner or report.get('_assigned', False)
        case 'report.manage':             # 改標題、截止日、指派
            return admin or owner
        case 'report.reassign':           # 換專案經理
            return admin
        case 'report.delete':
            return admin or (owner and report['status'] == 'drafting')
        case 'report.submit':             # 整本送核定（另外要各節都已核可，在 API 檢查）
            return owner and report['status'] in ('drafting', 'revising')
        case 'report.revise':             # 定版後開始修訂
            return owner and report['status'] == 'frozen'
        case 'report.cancel_revision':    # 修訂中、還沒改任何節時取消修訂
            return owner and report['status'] == 'revising'
        case 'report.withdraw':           # 抽回整本核定
            return owner and report['status'] == 'approving'
        case 'report.export':             # 草稿匯出含內容：只有專案經理
            return owner
        case 'section.read':              # 草稿內容：專案經理、被指派者、目前輪到的簽核人（含代理）
            return owner or assigned or section.get('_approver', False)
        case 'section.edit':              # 另外要沒有別人持有編輯鎖（在 API 檢查）
            return (owner or acct == section.get('writer')) and section['status'] == 'draft' \
                and report['status'] in ('drafting', 'revising')
        case 'section.submit':            # 送審：條件同編輯
            return can(u, 'section.edit', report, section)
        case 'section.approve':           # 核可／退回／加簽：目前關卡的簽核人或其代理人
            return section['status'] == 'submitted' and section.get('_approver', False)
        case 'section.withdraw':          # 抽回：送審人或專案經理
            return section['status'] == 'submitted' and (owner or acct == section.get('_started_by'))
        case 'section.reopen':            # 已核可的節重新開放修改；修訂中也可以重新開放已定版（凍結）的節
            return owner and ((section['status'] == 'approved' and report['status'] in ('drafting', 'revising'))
                              or (section['status'] == 'frozen' and report['status'] == 'revising'))
        case 'section.attach':            # 上傳參考附件：專案經理、撰稿人、審稿人；報告還在編製或修訂中
            return (owner or assigned) and report['status'] in ('drafting', 'revising')
        case 'section.unlock':            # 強制解除別人的編輯鎖
            return admin or owner
    return False


def caps(u, actions, report=None, section=None):
    return {a.split('.')[-1]: can(u, a, report, section) for a in actions}
