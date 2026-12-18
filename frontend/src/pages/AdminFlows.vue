<script setup lang="ts">
import { computed, ref } from 'vue'
import { api, reportTypes, type ReportType } from '../api'

interface Flow { id: number; scope: 'section' | 'edition'; report_type: string; type_name: string | null; dept_code: string | null; steps: string[]; step_names: string[]; problems: string[] }
const flows = ref<Flow[]>([]), depts = ref<string[]>([]), tokens = ref<Record<string, string>>({}), dflt = ref<string[]>([])
const edTokens = ref<Record<string, string>>({}), edDflt = ref<string[]>([])
const types = ref<ReportType[]>([]), users = ref<any[]>([]), msg = ref(''), editing = ref<number | null>(null)
type Scope = 'section' | 'edition'
const blank = (scope: Scope = 'section') => ({ scope, report_type: types.value[0]?.code ?? '', dept_code: '', steps: [...(scope === 'edition' ? edDflt.value : dflt.value)] })
const form = ref<{ scope: Scope; report_type: string; dept_code: string; steps: string[] }>({ scope: 'section', report_type: '', dept_code: '', steps: [] })
const formTokens = computed(() => form.value.scope === 'edition' ? edTokens.value : tokens.value)
function setScope(scope: Scope) { if (!editing.value) form.value = { ...blank(scope), report_type: form.value.report_type } }
const pick = ref('')

async function load() {
  const r = await api('/flows')
  flows.value = r.flows; depts.value = r.depts; tokens.value = r.tokens; dflt.value = r.default
  edTokens.value = r.edition_tokens; edDflt.value = r.edition_default
}
const label = (s: string) => tokens.value[s] ?? edTokens.value[s] ?? (users.value.find(u => u.account === s)?.name ?? s) + `（${s}）`
const activeUsers = computed(() => users.value.filter(u => u.active))
const byType = computed(() => types.value.map(t => ({ t, rows: flows.value.filter(f => f.report_type === t.code && f.scope === 'section'),
  edition: flows.value.find(f => f.report_type === t.code && f.scope === 'edition') })))

function edit(f: Flow) { editing.value = f.id; form.value = { scope: f.scope, report_type: f.report_type, dept_code: f.dept_code ?? '', steps: [...f.steps] }; msg.value = '' }
function reset() { editing.value = null; form.value = blank(); msg.value = '' }
function add() { if (pick.value) { form.value.steps.push(pick.value); pick.value = '' } }
function move(i: number, d: number) { const s = form.value.steps, j = i + d; if (j < 0 || j >= s.length) return; [s[i], s[j]] = [s[j], s[i]] }
async function save() {
  msg.value = ''
  const body = { ...form.value, dept_code: form.value.dept_code || null }
  try {
    await (editing.value ? api(`/flows/${editing.value}`, { method: 'PUT', body }) : api('/flows', { body }))
    msg.value = '已儲存；之後的送審套用新路線'
    await load(); editing.value = null; form.value = blank()
  } catch (e: any) { msg.value = e.message }
}
async function remove(f: Flow) {
  const what = f.scope === 'edition' ? '整本核定' : f.dept_code ?? '所有部門'
  if (!confirm(`刪除「${f.type_name ?? f.report_type}／${what}」的路線？之後改用${f.scope === 'edition' ? '系統預設' : '上一層的路線'}。`)) return
  try { await api(`/flows/${f.id}`, { method: 'DELETE' }); if (editing.value === f.id) reset(); await load() } catch (e: any) { msg.value = e.message }
}
Promise.all([load(), reportTypes().then(t => (types.value = t)), api('/users').then(u => (users.value = u))]).then(() => (form.value = blank()))
</script>

<template>
  <div class="space-y-4">
    <div class="card text-sm space-y-1">
      <h1 class="font-bold text-base">簽核路線</h1>
      <p>章節送審時依序找：<b>報告類型＋該節部門</b> 的路線 → <b>報告類型＋所有部門</b> 的路線 → 系統預設（{{ dflt.map(label).join(' → ') }}）。</p>
      <p><b>整本核定</b>（各節都核可後，專案經理把整本送核定）每種報告類型一條路線，不分部門；沒有設定時預設由 {{ edDflt.map(label).join(' → ') }} 核定。</p>
      <p class="text-xs text-slate-500">「該節審稿人」「專案經理」「專案經理的主管」會換成每一節、每本報告實際指派的人；沒有指派審稿人時跳過那一關，相鄰同一人會合併，送審人自己是第一關時跳過。改路線只影響之後的送審，已送審的照原路線走完。</p>
    </div>

    <form class="card space-y-3" @submit.prevent="save">
      <h2 class="font-bold">{{ editing ? '修改路線' : '新增路線' }}</h2>
      <div class="flex gap-4 text-sm">
        <label><input type="radio" :checked="form.scope === 'section'" :disabled="!!editing" @change="setScope('section')" /> 章節送審</label>
        <label><input type="radio" :checked="form.scope === 'edition'" :disabled="!!editing" @change="setScope('edition')" /> 整本核定</label>
      </div>
      <div class="flex flex-wrap gap-2">
        <label class="text-xs w-56">報告類型
          <select v-model="form.report_type" class="input" required>
            <option v-for="t in types" :key="t.code" :value="t.code">{{ t.name }}（{{ t.code }}）{{ t.active ? '' : '・停用' }}</option></select></label>
        <label v-if="form.scope === 'section'" class="text-xs w-56">部門
          <input v-model="form.dept_code" class="input" list="flow-depts" placeholder="空白＝所有部門" />
          <datalist id="flow-depts"><option v-for="d in depts" :key="d" :value="d" /></datalist></label>
      </div>
      <div>
        <p class="text-xs mb-1">關卡（由上往下依序簽核）</p>
        <ol class="space-y-1">
          <li v-for="(s, i) in form.steps" :key="i + s" class="flex items-center gap-2 text-sm">
            <span class="w-6 text-right text-slate-400">{{ i + 1 }}.</span>
            <span class="flex-1 rounded border px-2 py-1" :class="s.startsWith('$') ? 'bg-blue-50 border-blue-200' : 'border-slate-200'">{{ label(s) }}</span>
            <button type="button" class="btn-ghost" :disabled="i === 0" @click="move(i, -1)">↑</button>
            <button type="button" class="btn-ghost" :disabled="i === form.steps.length - 1" @click="move(i, 1)">↓</button>
            <button type="button" class="btn-ghost" @click="form.steps.splice(i, 1)">移除</button>
          </li>
        </ol>
        <p v-if="!form.steps.length" class="text-xs text-red-600">至少要有一關</p>
        <div class="flex gap-2 mt-2">
          <select v-model="pick" class="input w-72">
            <option value="">加一關…</option>
            <optgroup label="依指派自動帶入"><option v-for="(n, k) in formTokens" :key="k" :value="k">{{ n }}</option></optgroup>
            <optgroup label="固定的人"><option v-for="u in activeUsers" :key="u.account" :value="u.account">{{ u.name }}（{{ u.account }}）{{ u.dept_code ? '・' + u.dept_code : '' }}</option></optgroup>
          </select>
          <button type="button" class="btn-ghost" :disabled="!pick" @click="add">加入</button>
        </div>
      </div>
      <div class="flex gap-2">
        <button class="btn" :disabled="!form.steps.length">{{ editing ? '儲存修改' : '新增' }}</button>
        <button v-if="editing" type="button" class="btn-ghost" @click="reset">取消修改</button>
      </div>
      <p v-if="msg" class="text-sm text-slate-600">{{ msg }}</p>
    </form>

    <div v-for="g in byType" :key="g.t.code" class="card">
      <h2 class="font-bold">{{ g.t.name }} <span class="text-xs text-slate-400">{{ g.t.code }}</span></h2>
      <table class="w-full mt-1">
        <thead><tr><th class="th w-48">部門</th><th class="th">路線</th><th class="th w-32"></th></tr></thead>
        <tbody>
          <tr v-for="f in g.rows" :key="f.id" :class="editing === f.id ? 'bg-amber-50' : ''">
            <td class="td">{{ f.dept_code ?? '所有部門（此類型預設）' }}</td>
            <td class="td">{{ f.step_names.join(' → ') }}
              <span v-if="f.problems.length" class="block text-xs text-red-600">⚠ {{ f.problems.join('、') }} 不存在或已停用，送審會失敗，請修改</span></td>
            <td class="td whitespace-nowrap"><button class="btn-ghost" @click="edit(f)">修改</button> <button class="btn-ghost" @click="remove(f)">刪除</button></td>
          </tr>
          <tr v-if="!g.rows.some(f => !f.dept_code)" class="text-slate-400">
            <td class="td">{{ g.rows.length ? '其他部門' : '所有部門' }}</td><td class="td">系統預設：{{ dflt.map(label).join(' → ') }}</td><td class="td"></td></tr>
          <tr :class="[g.edition && editing === g.edition.id ? 'bg-amber-50' : '', 'border-t-2']">
            <td class="td font-medium">整本核定</td>
            <td v-if="g.edition" class="td">{{ g.edition.step_names.join(' → ') }}
              <span v-if="g.edition.problems.length" class="block text-xs text-red-600">⚠ {{ g.edition.problems.join('、') }} 不存在或已停用，送核定會失敗，請修改</span></td>
            <td v-else class="td text-slate-400">系統預設：{{ edDflt.map(label).join(' → ') }}</td>
            <td class="td whitespace-nowrap"><template v-if="g.edition"><button class="btn-ghost" @click="edit(g.edition)">修改</button> <button class="btn-ghost" @click="remove(g.edition)">刪除</button></template></td></tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
