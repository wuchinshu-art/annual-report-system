<script setup lang="ts">
import { ref } from 'vue'
import { api } from '../api'
import { useAuth } from '../store'
import { router } from '../router'
import Badge from '../components/Badge.vue'
const props = defineProps<{ id: string }>()
const auth = useAuth(), rep = ref<any>(null), users = ref<any[]>([]), msg = ref(''), owner = ref('')
async function load() {
  rep.value = await api(`/reports/${props.id}`)
  owner.value = rep.value.owner
  if (rep.value.can.manage) users.value = await api('/users')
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
      <a v-if="rep.can.export" class="btn" :href="`/api/reports/${rep.id}/export.docx`">匯出 Word 草稿</a>
      <button v-if="rep.can.delete" class="btn-danger" @click="remove">刪除</button>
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
              <td class="td"><input type="date" class="input" :value="s.due_date" @change="assign(s, 'due_date', ($event.target as HTMLInputElement).value)" /></td>
            </template>
            <template v-else><td class="td">{{ s.dept_code }}</td><td class="td">{{ s.writer_name }}</td><td class="td">{{ s.reviewer_name }}</td><td class="td">{{ s.due_date }}</td></template>
            <td class="td"><Badge :s="s.status" /></td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
