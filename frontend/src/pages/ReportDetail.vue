<script setup lang="ts">
import { ref } from 'vue'
import { ApiError, api, dueClass, fmt } from '../api'
import { useRoute } from 'vue-router'
import { useAuth } from '../store'
import { router } from '../router'
import Badge from '../components/Badge.vue'
const props = defineProps<{ id: string }>()
const auth = useAuth(), rep = ref<any>(null), users = ref<any[]>([]), msg = ref(''), owner = ref('')
const ed = ref<any>(null), note = ref(''), extraTo = ref('')
msg.value = (useRoute().query.carried as string) ?? ''
async function load() {
  try { rep.value = await api(`/reports/${props.id}`) }
  catch (e: any) { if (e instanceof ApiError && e.status === 404) { router.push('/inbox'); return } throw e }
  owner.value = rep.value.owner
  ed.value = await api(`/reports/${props.id}/editions`)
  if (rep.value.can.manage || ed.value.current?.can_approve) users.value = await api('/users')
}
// 整本核定：送核定、核可、退回、加簽、抽回
async function edAct(path: string, body: any = {}, ok = '') {
  msg.value = ''
  try {
    await api(path, { body: { comment: note.value || null, ...body } })
    note.value = ''; extraTo.value = ''; msg.value = ok
    await load()
  } catch (e: any) { msg.value = e.message }
}
const ED_STATUS: Record<string, string> = { pending: '核定中', approved: '已核定', returned: '已退回', cancelled: '已抽回' }
const ACTION: Record<string, string> = { approve: '核可', return: '退回' }
const frozen = () => ed.value?.editions.find((e: any) => e.frozen_at)
async function revise() {
  if (!confirm(`開始修訂「${rep.value.title}」？\n報告變成修訂中，各節仍維持定版內容；請只重新開放要修改的節，改完核可後再送核定，定版成下一個版次。目前的定版 ${frozen()?.label ?? ''} 會保留。`)) return
  await edAct(`/reports/${rep.value.id}/revise`, {}, '已開始修訂：請在要修改的節按「重新開放修改」')
}
async function cancelRevision() {
  if (!confirm(`取消修訂，回到定版 ${frozen()?.label ?? ''}？`)) return
  msg.value = ''
  try { await api(`/reports/${rep.value.id}/revise/cancel`, { method: 'POST' }); msg.value = '已取消修訂'; await load() } catch (e: any) { msg.value = e.message }
}
async function act(fn: () => Promise<any>, ok = '已儲存') {
  msg.value = ''
  try { await fn(); msg.value = ok; await load() } catch (e: any) { msg.value = e.message }
}
const assign = (s: any, k: string, v: string) => act(() => api(`/sections/${s.id}/assign`, { method: 'PUT', body: { [k]: v || null } }))
const patch = (body: any) => act(() => api(`/reports/${props.id}`, { method: 'PATCH', body }))
async function remove() {
  if (!confirm(`刪除「${rep.value.title}」？所有章節與版本都會刪除。`)) return
  try { await api(`/reports/${props.id}`, { method: 'DELETE' }); router.push('/') } catch (e: any) { msg.value = e.message }
}
const isPm = (u: any) => !u.roles || u.roles.includes('pm') || u.roles.includes('admin')
const pms = () => users.value.filter(u => u.active !== 0)
load()
</script>

<template>
  <div v-if="rep" class="space-y-4">
    <div class="card flex flex-wrap items-center gap-3">
      <div>
        <h1 class="text-lg font-bold">{{ rep.title }} <Badge :s="rep.status" /></h1>
        <p class="text-sm text-slate-500">{{ rep.type_name }}・範本：{{ rep.template_name }}・專案經理：{{ rep.owner_name }}</p>
      </div>
      <label v-if="rep.can.manage" class="text-xs ml-auto">截止日
        <input type="date" class="input" :value="rep.due_date" @change="patch({ due_date: ($event.target as HTMLInputElement).value || null })" /></label>
      <label v-if="rep.can.reassign" class="text-xs">專案經理
        <select v-model="owner" class="input" @change="patch({ owner })">
          <optgroup label="專案經理"><option v-for="u in pms().filter(isPm)" :key="u.account" :value="u.account">{{ u.name }}（{{ u.account }}）</option></optgroup>
          <optgroup label="其他帳號（選了會自動加上專案經理角色）"><option v-for="u in pms().filter(x => !isPm(x))" :key="u.account" :value="u.account">{{ u.name }}（{{ u.account }}）</option></optgroup>
        </select></label>
      <a v-if="rep.can.export" class="btn-ghost" :href="`/api/reports/${rep.id}/export.docx`">匯出 Word 草稿</a>
      <button v-if="rep.can.delete" class="btn-danger" @click="remove">刪除</button>
    </div>
    <div v-if="ed" class="card space-y-2 text-sm">
      <h2 class="font-bold">整本核定與定版</h2>
      <p v-if="rep.status === 'frozen' && frozen()" class="rounded bg-blue-50 border border-blue-200 p-2">
        已定版 <b>{{ frozen().label }}</b>（{{ fmt(frozen().frozen_at) }}），各節已凍結，不能再修改。
        <a v-if="frozen().can_download" class="btn ml-2" :href="`/api/editions/${frozen().id}/document.docx`">下載定版 Word</a>
        <button v-if="rep.can.revise" class="btn-ghost ml-2" @click="revise">開始修訂</button></p>
      <p v-if="rep.status === 'revising'" class="rounded bg-purple-50 border border-purple-200 p-2">
        修訂中（上次定版 <b>{{ frozen()?.label }}</b>）。在要修改的節按「重新開放修改」，改完核可後送核定，定版成下一個版次。
        <a v-if="frozen()?.can_download" class="text-blue-700 hover:underline ml-1" :href="`/api/editions/${frozen().id}/document.docx`">下載 {{ frozen()?.label }}</a>
        <button v-if="rep.can.cancel_revision" class="btn-ghost ml-2" @click="cancelRevision">取消修訂</button></p>
      <template v-if="ed.current">
        <p>{{ ed.current.label }} 核定中，目前輪到 <b>{{ ed.current.assignee_name ?? ed.current.assignee }}</b>
          <span v-if="ed.current.proxy_for" class="text-amber-700">（你代理 {{ ed.current.proxy_for }} 核定）</span>。
          核定中各節都不能修改。
          <a v-if="ed.editions[0]?.can_download" class="text-blue-700 hover:underline" :href="`/api/editions/${ed.current.edition_id}/document.docx`">下載送核定的 Word</a></p>
        <template v-if="ed.current.can_approve || rep.can.withdraw">
          <textarea v-model="note" class="input" rows="2" :placeholder="ed.current.can_approve ? '核定意見（退回時必填）' : '說明（選填）'"></textarea>
          <div class="flex flex-wrap items-center gap-2">
            <template v-if="ed.current.can_approve">
              <button class="btn" @click="edAct(`/editions/${ed.current.edition_id}/approve`, {}, '已核可')">核可</button>
              <button class="btn-danger" @click="edAct(`/editions/${ed.current.edition_id}/return`, {}, '已退回專案經理')">退回</button>
              <select v-model="extraTo" class="input w-48"><option value="">加簽給…</option>
                <option v-for="x in users" :key="x.account" :value="x.account">{{ x.name }}（{{ x.account }}）</option></select>
              <button class="btn-ghost" :disabled="!extraTo" @click="edAct(`/editions/${ed.current.edition_id}/extra`, { account: extraTo }, '已加簽')">加簽</button>
            </template>
            <button v-if="rep.can.withdraw" class="btn-ghost" @click="edAct(`/reports/${rep.id}/withdraw`, {}, '已抽回')">抽回</button>
          </div>
        </template>
      </template>
      <template v-if="rep.can.submit && ed.not_ready">
        <p v-if="ed.not_ready.length" class="text-slate-600">還有 <b>{{ ed.not_ready.length }}</b> 節沒有核可，全部核可後才能送核定：
          <span class="text-xs text-slate-500">{{ ed.not_ready.slice(0, 8).map((s: any) => `${s.code ?? ''} ${s.title}`).join('、') }}{{ ed.not_ready.length > 8 ? '…' : '' }}</span></p>
        <p v-else class="text-green-700">各節都已核可，可以送核定。</p>
        <p class="text-xs" :class="ed.route.error ? 'text-red-600' : 'text-slate-500'">
          <template v-if="ed.route.error">無法送核定：{{ ed.route.error }}</template>
          <template v-else>送核定後依序由 {{ ed.route.steps.map((s: any) => s.name).join(' → ') }} 核定；系統這時產生正式 Word，核定通過即定版，之後不能再修改。</template></p>
        <textarea v-model="note" class="input" rows="2" placeholder="說明（選填）"></textarea>
        <button class="btn" :disabled="!!ed.not_ready.length || !!ed.route.error" @click="edAct(`/reports/${rep.id}/submit`, {}, '已送核定')">送核定</button>
      </template>
      <details v-if="ed.editions.length" class="text-xs">
        <summary class="cursor-pointer text-slate-500">版次與核定紀錄（{{ ed.editions.length }}）</summary>
        <div v-for="e in ed.editions" :key="e.id" class="mt-2">
          <p class="font-medium">{{ e.label }}<span v-if="e.frozen_at" class="text-blue-700">・已定版 {{ fmt(e.frozen_at) }}</span>
            <a v-if="e.can_download" class="ml-2 text-blue-700 hover:underline" :href="`/api/editions/${e.id}/document.docx`">下載</a></p>
          <div v-for="a in e.approvals" :key="a.id" class="ml-2">
            <p>{{ ED_STATUS[a.status] }}・{{ a.started_by_name }} 送核定 {{ fmt(a.started_at) }}<span v-if="a.note" class="text-slate-500">「{{ a.note }}」</span></p>
            <ul class="ml-2 border-l pl-2">
              <li v-for="st in a.steps" :key="st.seq">{{ st.assignee_name ?? st.assignee }}<span v-if="st.kind === 'extra'">（加簽）</span>：
                <template v-if="st.action">{{ ACTION[st.action] }}<span v-if="st.proxy_for">（{{ st.acted_by_name }} 代理）</span> {{ fmt(st.acted_at) }}
                  <span v-if="st.comment" class="text-slate-500">「{{ st.comment }}」</span></template>
                <template v-else-if="a.status === 'pending' && st.seq === a.cur_seq">待核定</template>
                <template v-else>—</template></li>
            </ul>
          </div>
        </div>
      </details>
    </div>
    <p v-if="msg" class="text-sm text-slate-600">{{ msg }}</p>
    <p v-if="auth.isAdmin && !rep.can.export" class="text-xs text-slate-500">admin 可管理結構、指派與專案經理；章節內容只有專案經理與被指派的撰稿人看得到。</p>
    <div v-for="c in rep.chapters" :key="c.id" class="card">
      <h2 class="font-bold">{{ c.title }}</h2>
      <p v-if="c.guide" class="text-xs text-slate-500 italic mb-1">{{ c.guide }}</p>
      <table class="w-full">
        <thead><tr><th class="th w-12">代碼</th><th class="th">節</th><th class="th w-48">負責部門</th><th class="th w-40">撰稿人</th><th class="th w-40">審稿人</th><th class="th w-36">截止日</th><th class="th w-20">狀態</th></tr></thead>
        <tbody>
          <tr v-for="s in c.sections" :key="s.id">
            <td class="td text-slate-400">{{ s.code }}</td>
            <td class="td">
              <RouterLink v-if="s.can.read" :to="`/sections/${s.id}`" class="text-blue-700 hover:underline">{{ s.title }}</RouterLink>
              <span v-else>{{ s.title }}</span>
              <span v-if="s.kind === 'upload'" class="ml-1 text-xs text-slate-500">（上傳 Word）</span>
              <span class="ml-1 text-xs text-slate-400">v{{ s.current_ver }}</span>
            </td>
            <template v-if="rep.can.manage">
              <td class="td"><input class="input" :value="s.dept_code" @change="assign(s, 'dept_code', ($event.target as HTMLInputElement).value)" /></td>
              <td class="td"><select class="input" :value="s.writer ?? ''" @change="assign(s, 'writer', ($event.target as HTMLSelectElement).value)">
                <option value="">未指派</option><option v-for="u in users" :key="u.account" :value="u.account">{{ u.name }}</option></select></td>
              <td class="td"><select class="input" :value="s.reviewer ?? ''" @change="assign(s, 'reviewer', ($event.target as HTMLSelectElement).value)">
                <option value="">（直接由專案經理核可）</option><option v-for="u in users" :key="u.account" :value="u.account">{{ u.name }}</option></select></td>
              <td class="td"><input type="date" class="input" :class="dueClass(s.due_date, s.status)" :value="s.due_date" @change="assign(s, 'due_date', ($event.target as HTMLInputElement).value)" /></td>
            </template>
            <template v-else><td class="td">{{ s.dept_code }}</td><td class="td">{{ s.writer_name }}</td><td class="td">{{ s.reviewer_name }}</td><td class="td" :class="dueClass(s.due_date, s.status)">{{ s.due_date }}</td></template>
            <td class="td"><Badge :s="s.status" /></td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
