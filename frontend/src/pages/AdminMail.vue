<script setup lang="ts">
import { ref } from 'vue'
import { api, fmt } from '../api'
const data = ref<any>(null), status = ref('all'), msg = ref('')
const EVENT: Record<string, string> = {
  assign: '指派', submit: '送審', next: '往下呈', approved: '章節核可', returned: '章節退回', extra: '加簽', withdrawn: '抽回',
  edition_submit: '送核定', edition_next: '核定往下呈', edition_extra: '核定加簽', edition_returned: '核定退回', edition_withdrawn: '核定抽回', edition_frozen: '定版',
}
const load = async () => { data.value = await api(`/mail-outbox?status=${status.value}`) }
async function retry(m: any) {
  msg.value = ''
  try { await api(`/mail-outbox/${m.id}/retry`, { method: 'POST' }); msg.value = '已重新排入，稍後寄出'; await load() } catch (e: any) { msg.value = e.message }
}
load()
</script>

<template>
  <div v-if="data" class="card space-y-2">
    <div class="flex flex-wrap items-center gap-3">
      <h1 class="font-bold">郵件通知</h1>
      <span class="text-sm" :class="data.enabled ? 'text-slate-600' : 'text-amber-700'">
        {{ data.enabled ? `郵件伺服器 ${data.server}，寄件人 ${data.sender}` : '沒有設定 SMTP_HOST：通知只排入佇列，不會寄出' }}</span>
      <span class="text-xs">已寄 {{ data.stats.sent }}・待寄 {{ data.stats.pending }}・<span class="text-red-600">失敗 {{ data.stats.failed }}</span></span>
      <select v-model="status" class="input w-32 ml-auto" @change="load">
        <option value="all">全部</option><option value="pending">待寄</option><option value="failed">失敗</option><option value="sent">已寄</option></select>
      <button class="btn-ghost" @click="load">重新整理</button>
    </div>
    <p v-if="msg" class="text-sm text-slate-600">{{ msg }}</p>
    <table class="w-full">
      <thead><tr><th class="th w-40">時間</th><th class="th w-24">事件</th><th class="th w-48">收件人</th><th class="th">主旨</th><th class="th w-56">狀態</th></tr></thead>
      <tbody><tr v-for="m in data.mails" :key="m.id">
        <td class="td text-xs whitespace-nowrap">{{ fmt(m.created_at) }}</td><td class="td text-xs">{{ EVENT[m.event] ?? m.event }}</td>
        <td class="td text-xs">{{ m.name ?? m.account }}<br /><span class="text-slate-400">{{ m.to_addr || '（沒有 email）' }}</span></td>
        <td class="td text-xs">{{ m.subject }}</td>
        <td class="td text-xs">
          <span v-if="m.sent_at" class="text-green-700">已寄 {{ fmt(m.sent_at) }}</span>
          <template v-else><span :class="m.last_error ? 'text-red-600' : 'text-slate-500'">{{ m.last_error ? `失敗（${m.attempts} 次）：${m.last_error}` : '待寄' }}</span>
            <button v-if="m.last_error" class="btn-ghost ml-1 py-0" @click="retry(m)">重寄</button></template>
        </td></tr></tbody>
    </table>
  </div>
</template>
