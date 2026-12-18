import { router } from './router'

export class ApiError extends Error { constructor(public status: number, public code: string, message: string) { super(message) } }

export async function api<T = any>(path: string, opt: { method?: string; body?: any } = {}): Promise<T> {
  const form = opt.body instanceof FormData
  const r = await fetch('/api' + path, {
    method: opt.method ?? (opt.body ? 'POST' : 'GET'), credentials: 'same-origin',
    headers: opt.body && !form ? { 'Content-Type': 'application/json' } : undefined,
    body: opt.body ? (form ? opt.body : JSON.stringify(opt.body)) : undefined,
  })
  if (r.status === 401 && path !== '/auth/login') { router.push('/login'); throw new ApiError(401, 'unauthenticated', '請先登入') }
  const data = r.headers.get('content-type')?.includes('json') ? await r.json() : r
  if (r.status === 403 && data.error === 'must_change_password') router.push('/account/password')
  if (!r.ok) throw new ApiError(r.status, data.error ?? 'error', data.message ?? '發生錯誤')
  return data
}

export interface ReportType { code: string; name: string; description: string | null; active: number; seq: number; templates: number; reports: number }
/** 報告類型由 admin 維護；一般使用者只拿到啟用中的。 */
export const reportTypes = () => api('/report-types') as Promise<ReportType[]>
export const STATUS: Record<string, [string, string]> = {
  draft: ['草稿', 'bg-slate-100 text-slate-600'], submitted: ['送審中', 'bg-amber-100 text-amber-700'],
  approved: ['已核可', 'bg-green-100 text-green-700'], frozen: ['已凍結', 'bg-blue-100 text-blue-700'],
  drafting: ['撰稿中', 'bg-slate-100 text-slate-600'], approving: ['核定中', 'bg-amber-100 text-amber-700'],
  revising: ['修訂中', 'bg-purple-100 text-purple-700'],
}
export const fmt = (s?: string | null) => s ? new Date(s).toLocaleString('zh-TW', { timeZone: 'Asia/Taipei', hour12: false }) : ''

/** 截止日標色：還沒送審或核可的節，逾期紅、3 天內（含今天）黃。 */
export function dueClass(due?: string | null, status?: string) {
  if (!due || (status && !['draft', 'submitted'].includes(status))) return ''
  const today = new Date().toLocaleDateString('sv-SE', { timeZone: 'Asia/Taipei' })
  const days = (Date.parse(due) - Date.parse(today)) / 86400000
  return days < 0 ? 'text-red-600 font-medium' : days <= 3 ? 'text-amber-600 font-medium' : ''
}
