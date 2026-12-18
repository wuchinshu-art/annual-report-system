<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { api } from '../api'
import { useAuth } from '../store'
import { router } from '../router'
import Badge from '../components/Badge.vue'
const auth = useAuth()
const reports = ref<any[]>([]), templates = ref<any[]>([]), pms = ref<any[]>([]), error = ref('')
const isPm = (u: any) => u.roles.includes('pm') || u.roles.includes('admin')
const form = ref({ template_id: 0, year: new Date().getFullYear() + 1, title: '', due_date: '', owner: '', prev_report_id: 0 })
const canCreate = computed(() => auth.isAdmin || auth.isPm)
// 可以沿用的報告：同一種、較早年度、定版過（已定版或修訂中）、自己能管理的
const candidates = computed(() => {
  const t = templates.value.find(x => x.id === form.value.template_id)
  return reports.value.filter(r => t && r.report_type === t.report_type && r.year < form.value.year
    && ['frozen', 'revising'].includes(r.status) && r.can.manage)
})
watch(candidates, c => { if (!c.some(r => r.id === form.value.prev_report_id)) form.value.prev_report_id = c[0]?.id ?? 0 })
async function load() {
  reports.value = await api('/reports')
  if (canCreate.value) {
    templates.value = (await api<any[]>('/templates')).filter(t => t.active)
    form.value.template_id ||= templates.value[0]?.id
  }
  if (auth.isAdmin) pms.value = (await api<any[]>('/users')).filter(u => u.active)
}
async function create() {
  error.value = ''
  const b: any = { ...form.value }
  for (const k of ['title', 'due_date', 'owner', 'prev_report_id']) if (!b[k]) delete b[k]
  try {
    const r = await api('/reports', { body: b })
    const c = r.carry
    router.push({ path: `/reports/${r.id}`, query: c ? { carried: `已沿用「${c.from_title}」${c.edition} 的內容：${c.sections} 節` +
      (c.missing.length ? `；${c.missing.length} 節去年沒有對應的內容，維持空白範本（${c.missing.slice(0, 5).join('、')}${c.missing.length > 5 ? '…' : ''}）` : '') +
      '。上傳 Word 的節（財報）不沿用。' } : {} })
  } catch (e: any) { error.value = e.message }
}
load()
</script>

<template>
  <div class="space-y-4">
    <div class="card">
      <h2 class="font-bold mb-2">{{ auth.isAdmin ? '所有報告' : '我的報告' }}</h2>
      <table class="w-full">
        <thead><tr><th class="th">報告</th><th class="th">類型</th><th class="th">專案經理</th><th class="th">章節（已指派）</th><th class="th">截止日</th><th class="th">狀態</th></tr></thead>
        <tbody>
          <tr v-for="r in reports" :key="r.id" class="hover:bg-slate-50 cursor-pointer" @click="router.push(`/reports/${r.id}`)">
            <td class="td font-medium">{{ r.title }}</td><td class="td">{{ r.type_name }}</td><td class="td">{{ r.owner_name }}</td>
            <td class="td">{{ r.sections }}（{{ r.assigned }}）</td><td class="td">{{ r.due_date }}</td><td class="td"><Badge :s="r.status" /></td>
          </tr>
          <tr v-if="!reports.length"><td class="td text-slate-400" colspan="6">還沒有報告</td></tr>
        </tbody>
      </table>
    </div>
    <form v-if="canCreate" class="card grid grid-cols-6 gap-2 items-end" @submit.prevent="create">
      <h2 class="font-bold col-span-6">建立報告</h2>
      <label class="col-span-2 text-xs">範本
        <select v-model.number="form.template_id" class="input"><option v-for="t in templates" :key="t.id" :value="t.id">{{ t.name }}（{{ t.type_name }}）</option></select></label>
      <label class="text-xs">年度<input v-model.number="form.year" type="number" class="input" /></label>
      <label class="col-span-2 text-xs">標題（空白自動產生）<input v-model="form.title" class="input" /></label>
      <label class="text-xs">截止日<input v-model="form.due_date" type="date" class="input" /></label>
      <label class="col-span-3 text-xs">底稿
        <select v-model.number="form.prev_report_id" class="input">
          <option :value="0">空白範本</option>
          <option v-for="r in candidates" :key="r.id" :value="r.id">沿用「{{ r.title }}」最後一次定版的內容</option>
        </select></label>
      <label v-if="auth.isAdmin" class="col-span-2 text-xs">專案經理（空白＝自己）
        <select v-model="form.owner" class="input"><option value="">—</option>
          <optgroup label="專案經理"><option v-for="u in pms.filter(isPm)" :key="u.account" :value="u.account">{{ u.name }}（{{ u.account }}）</option></optgroup>
          <optgroup label="其他帳號（選了會自動加上專案經理角色）"><option v-for="u in pms.filter(x => !isPm(x))" :key="u.account" :value="u.account">{{ u.name }}（{{ u.account }}）</option></optgroup>
        </select></label>
      <button class="btn" :disabled="!form.template_id">建立</button>
      <p v-if="error" class="col-span-6 text-sm text-red-600">{{ error }}</p>
      <p v-if="!templates.length" class="col-span-6 text-sm text-slate-500">還沒有啟用中的範本，請 admin 先匯入。</p>
    </form>
  </div>
</template>
