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
        case 'report.export':             # 草稿匯出含內容：只有專案經理
            return owner
        case 'section.read':              # 草稿內容：專案經理與被指派者；admin 預設不看內容
            return owner or assigned
        case 'section.edit':
            return (owner or acct == section.get('writer')) and section['status'] == 'draft' \
                and report['status'] in ('drafting', 'revising')
    return False


def caps(u, actions, report=None, section=None):
    return {a.split('.')[-1]: can(u, a, report, section) for a in actions}
