<script setup lang="ts">
import { computed, ref } from 'vue'
import { api, fmt } from '../api'
const blank = () => ({ account: '', name: '', dept_code: '', admin: false, pm: false, password: '' })
const users = ref<any[]>([]), msg = ref(''), err = ref(''), add = ref(blank()), q = ref('')
const resetFor = ref(''), resetPw = ref('')
const load = async () => { users.value = await api('/users') }
const shown = computed(() => users.value.filter(u => !q.value || `${u.account} ${u.name} ${u.dept_code ?? ''}`.includes(q.value)))
const locked = (u: any) => u.locked_until && new Date(u.locked_until) > new Date()
const say = (m: string) => { msg.value = m; err.value = '' }
const fail = (e: any) => { err.value = e.message; msg.value = '' }

async function save(u: any, body: any) {
  try { await api(`/users/${u.account}`, { method: 'PUT', body }); say(`已更新 ${u.account}`) } catch (e) { fail(e) }
  await load()
}
function toggleActive(u: any, e: Event) {
  if (u.active && !confirm(`停用 ${u.account} 後，這個帳號就不能登入（不論 AD 或系統密碼）。確定停用？`)) {
    (e.target as HTMLInputElement).checked = true
    return
  }
  save(u, { active: !u.active })
}
const toggleRole = (u: any, r: string) => save(u, { roles: u.roles.includes(r) ? u.roles.filter((x: string) => x !== r) : [...u.roles, r] })

async function create() {
  const a = add.value
  const body: any = { account: a.account, name: a.name || undefined, dept_code: a.dept_code || undefined,
    roles: [a.admin && 'admin', a.pm && 'pm'].filter(Boolean) }
  if (a.password) body.password = a.password
  try {
    await api('/users', { body })
    say(`已建立 ${a.account}` + (a.password ? '（第一次登入必須改密碼）' : '（用 AD 登入）'))
    add.value = blank()
  } catch (e) { fail(e) }
  await load()
}

async function setPassword(u: any, password: string | null) {
  if (password === null && !confirm(`移除 ${u.account} 的本機密碼？之後改用 AD 登入。`)) return
  try {
    await api(`/users/${u.account}/password`, { method: 'PUT', body: { password } })
    say(password ? `已重設 ${u.account} 的密碼並解除鎖定，對方下次登入必須改密碼` : `已移除 ${u.account} 的本機密碼`)
    resetFor.value = resetPw.value = ''
  } catch (e) { fail(e) }
  await load()
}
load()
</script>

<template>
  <div class="card space-y-3">
    <div class="flex items-center gap-3">
      <h1 class="font-bold">帳號管理</h1>
      <input v-model="q" class="input max-w-xs ml-auto" placeholder="搜尋帳號、姓名、部門" />
    </div>
    <p class="text-xs text-slate-500">
      只有這裡建立的帳號能登入，只有 admin 能管理。建立時設了密碼就是<b>系統密碼</b>帳號（不綁 AD，第一次登入必須改密碼）；沒設密碼就用 <b>AD</b> 密碼登入。要從 AD 改成系統密碼，按「設定」密碼即可；「改用 AD」會移除系統密碼。
      「帳號狀態」取消勾選＝停用，停用的帳號不能登入。登入時要輸入完全相同的帳號（例如 <code>test.sales</code> 與 <code>test_sales</code> 是不同帳號）。
      本機密碼連續輸錯 5 次鎖定 15 分鐘，重設密碼會解除鎖定並登出對方所有裝置。勾「手動維護」後，部門與主管不會被 AD 同步覆蓋。
    </p>
    <p v-if="msg" class="text-sm text-green-700">{{ msg }}</p>
    <p v-if="err" class="text-sm text-red-600">{{ err }}</p>

    <form class="flex flex-wrap gap-2 items-end border rounded p-3 bg-slate-50" @submit.prevent="create">
      <label class="text-xs">帳號<input v-model="add.account" class="input" pattern="[a-z0-9._\-]+" title="小寫英文、數字、. _ -" required /></label>
      <label class="text-xs">姓名<input v-model="add.name" class="input" /></label>
      <label class="text-xs">部門<input v-model="add.dept_code" class="input" /></label>
      <label class="text-xs">初始密碼（留白＝用 AD）<input v-model="add.password" class="input" type="password" autocomplete="new-password" /></label>
      <label class="text-xs flex items-center gap-1"><input v-model="add.pm" type="checkbox" />專案經理</label>
      <label class="text-xs flex items-center gap-1"><input v-model="add.admin" type="checkbox" />admin</label>
      <button class="btn">建立帳號</button>
    </form>

    <table class="w-full">
      <thead><tr>
        <th class="th">帳號</th><th class="th">姓名</th><th class="th">部門</th><th class="th">主管</th><th class="th">admin</th><th class="th">專案經理</th>
        <th class="th">手動維護</th><th class="th" title="停用的帳號不能登入">帳號狀態</th><th class="th">登入方式</th><th class="th">密碼</th>
      </tr></thead>
      <tbody>
        <tr v-for="u in shown" :key="u.account" :class="{ 'opacity-50': !u.active }">
          <td class="td">{{ u.account }}</td>
          <td class="td"><input class="input" :value="u.name" @change="save(u, { name: ($event.target as HTMLInputElement).value })" /></td>
          <td class="td"><input class="input" :value="u.dept_code" @change="save(u, { dept_code: ($event.target as HTMLInputElement).value, manual_override: true })" /></td>
          <td class="td"><input class="input" :value="u.manager" @change="save(u, { manager: ($event.target as HTMLInputElement).value, manual_override: true })" /></td>
          <td class="td"><input type="checkbox" :checked="u.roles.includes('admin')" @change="toggleRole(u, 'admin')" /></td>
          <td class="td"><input type="checkbox" :checked="u.roles.includes('pm')" @change="toggleRole(u, 'pm')" /></td>
          <td class="td"><input type="checkbox" :checked="!!u.manual_override" @change="save(u, { manual_override: !u.manual_override })" /></td>
          <td class="td text-xs whitespace-nowrap">
            <label class="flex items-center gap-1" :class="u.active ? 'text-green-700' : 'text-red-600'">
              <input type="checkbox" :checked="!!u.active" @change="toggleActive(u, $event)" />{{ u.active ? '啟用' : '已停用（不能登入）' }}
            </label>
          </td>
          <td class="td text-xs whitespace-nowrap">
            <span :title="u.has_password ? '用這裡設定的密碼登入，不經過 AD' : '用 AD（網域）密碼登入'">{{ u.has_password ? '系統密碼（不綁 AD）' : 'AD 密碼' }}</span>
            <span v-if="u.must_change_pw" class="text-amber-700">・待改密碼</span>
            <span v-if="locked(u)" class="text-red-600" :title="`鎖定到 ${fmt(u.locked_until)}`">・鎖定中</span>
          </td>
          <td class="td text-xs whitespace-nowrap">
            <form v-if="resetFor === u.account" class="flex gap-1" @submit.prevent="setPassword(u, resetPw)">
              <input v-model="resetPw" class="input w-32" type="password" placeholder="新密碼" autocomplete="new-password" required />
              <button class="btn">確定</button>
              <button type="button" class="btn-ghost" @click="resetFor = ''">取消</button>
            </form>
            <template v-else>
              <button class="btn-ghost" @click="resetFor = u.account; resetPw = ''">{{ u.has_password ? '重設' : '設定' }}</button>
              <button v-if="u.has_password" class="btn-ghost" @click="setPassword(u, null)">改用 AD</button>
            </template>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
