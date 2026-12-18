<script setup lang="ts">
import { ref } from 'vue'
import { api, dueClass, fmt } from '../api'
const box = ref<any>(null)
api('/inbox').then(r => (box.value = r))
</script>

<template>
  <div v-if="box" class="space-y-4">
    <div v-if="box.reports?.length" class="card">
      <h1 class="font-bold mb-2">待我核定的報告（{{ box.reports.length }}）</h1>
      <ul class="text-sm space-y-1">
        <li v-for="t in box.reports" :key="t.approval_id">
          <RouterLink :to="`/reports/${t.report_id}`" class="text-blue-700 hover:underline">{{ t.report_title }}</RouterLink>
          <span class="text-xs text-slate-400"> {{ t.label }}</span>
          <span v-if="t.kind === 'extra'" class="ml-1 text-xs text-purple-700">加簽</span>
          <span v-if="t.proxy_for" class="ml-1 text-xs text-amber-700">代理 {{ t.proxy_for }}</span>
          <span class="text-slate-500">・{{ t.started_by_name }} {{ fmt(t.started_at) }} 送核定</span>
        </li>
      </ul>
    </div>
    <div class="card">
      <h1 class="font-bold mb-2">待我簽核（{{ box.todo.length }}）</h1>
      <p v-if="!box.todo.length" class="text-sm text-slate-500">目前沒有待簽的章節。</p>
      <table v-else class="w-full">
        <thead><tr><th class="th">報告</th><th class="th">節</th><th class="th w-24">部門</th><th class="th w-32">送審人</th><th class="th w-44">送審時間</th><th class="th w-28">截止日</th></tr></thead>
        <tbody>
          <tr v-for="t in box.todo" :key="t.approval_id">
            <td class="td">{{ t.report_title }}</td>
            <td class="td"><RouterLink :to="`/sections/${t.section_id}`" class="text-blue-700 hover:underline">{{ t.code }} {{ t.title }}</RouterLink>
              <span class="text-xs text-slate-400"> v{{ t.ver }}</span>
              <span v-if="t.kind === 'extra'" class="ml-1 text-xs text-purple-700">加簽</span>
              <span v-if="t.proxy_for" class="ml-1 text-xs text-amber-700">代理 {{ t.proxy_for }}</span></td>
            <td class="td">{{ t.dept_code }}</td><td class="td">{{ t.started_by_name }}</td>
            <td class="td text-xs">{{ fmt(t.started_at) }}</td><td class="td" :class="dueClass(t.due_date, 'submitted')">{{ t.due_date }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <div class="card">
      <h2 class="font-bold mb-2">我送審中的章節（{{ box.submitted.length }}）</h2>
      <p v-if="!box.submitted.length" class="text-sm text-slate-500">沒有。</p>
      <ul v-else class="text-sm space-y-1">
        <li v-for="t in box.submitted" :key="t.approval_id">
          <RouterLink :to="`/sections/${t.section_id}`" class="text-blue-700 hover:underline">{{ t.code }} {{ t.title }}</RouterLink>
          <span class="text-slate-500">・{{ t.report_title }}・目前在 {{ t.assignee_name ?? t.assignee }}・{{ fmt(t.started_at) }} 送審</span>
        </li>
      </ul>
    </div>
  </div>
</template>
