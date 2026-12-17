<script setup lang="ts">
import { ref } from 'vue'
import { api } from '../api'
import { useAuth } from '../store'
const auth = useAuth(), data = ref<any>(null), users = ref<any[]>([]), msg = ref('')
const today = new Date().toLocaleDateString('sv-SE')
const form = ref({ account: '', proxy_account: '', start_date: today, end_date: today })
async function load() { data.value = await api('/proxies') }
async function add() {
  msg.value = ''
  try {
    await api('/proxies', { body: { ...form.value, account: form.value.account || null } })
    form.value.proxy_account = ''; msg.value = '已設定'; await load()
  } catch (e: any) { msg.value = e.message }
}
async function remove(p: any) {
  if (!confirm(`取消 ${p.proxy_name} 代理 ${p.account_name} 的設定？`)) return
  try { await api(`/proxies/${p.id}`, { method: 'DELETE' }); await load() } catch (e: any) { msg.value = e.message }
}
api('/users').then(r => (users.value = r))
load()
</script>

<template>
  <div v-if="data" class="space-y-4">
    <form class="card space-y-2" @submit.prevent="add">
      <h1 class="font-bold">設定代理人</h1>
      <p class="text-xs text-slate-500">請假或出差期間，代理人可以替你核可、退回或加簽輪到你的章節，紀錄上會註明是代理。期間含起訖兩天。</p>
      <div class="flex flex-wrap items-end gap-2">
        <label v-if="auth.isAdmin" class="text-xs w-48">被代理人（admin 可替別人設定）
          <select v-model="form.account" class="input"><option value="">我自己</option>
            <option v-for="u in users" :key="u.account" :value="u.account">{{ u.name }}（{{ u.account }}）</option></select></label>
        <label class="text-xs w-48">代理人
          <select v-model="form.proxy_account" class="input" required><option value="" disabled>請選擇</option>
            <option v-for="u in users" :key="u.account" :value="u.account">{{ u.name }}（{{ u.account }}）</option></select></label>
        <label class="text-xs">開始日<input v-model="form.start_date" type="date" class="input" required /></label>
        <label class="text-xs">結束日<input v-model="form.end_date" type="date" class="input" required /></label>
        <button class="btn">新增</button>
      </div>
      <p v-if="msg" class="text-sm text-slate-600">{{ msg }}</p>
    </form>
    <div v-for="[k, title] in ([['mine', '我的代理人'], ['for_others', '我代理的人'], ['all', '全部代理設定（admin）']] as const)" :key="k">
      <div v-if="data[k]" class="card">
        <h2 class="font-bold mb-2">{{ title }}</h2>
        <p v-if="!data[k].length" class="text-sm text-slate-500">沒有進行中或未來的設定。</p>
        <table v-else class="w-full">
          <thead><tr><th class="th">被代理人</th><th class="th">代理人</th><th class="th">期間</th><th class="th w-20"></th></tr></thead>
          <tbody>
            <tr v-for="p in data[k]" :key="p.id">
              <td class="td">{{ p.account_name }}（{{ p.account }}）</td><td class="td">{{ p.proxy_name }}（{{ p.proxy_account }}）</td>
              <td class="td">{{ p.start_date }} ～ {{ p.end_date }}</td>
              <td class="td"><button v-if="p.account === auth.me?.account || auth.isAdmin" class="btn-ghost" @click="remove(p)">取消</button></td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>
