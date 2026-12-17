<script setup lang="ts">
import { ref } from 'vue'
import { api, fmt } from '../api'
const logs = ref<any[]>([]), actor = ref('')
const load = async () => { logs.value = await api(`/audit?limit=300${actor.value ? `&actor=${encodeURIComponent(actor.value)}` : ''}`) }
load()
</script>

<template>
  <div class="card">
    <div class="flex gap-2 items-end mb-2"><h1 class="font-bold">稽核紀錄</h1>
      <input v-model="actor" class="input w-40 ml-auto" placeholder="帳號" /><button class="btn-ghost" @click="load">查詢</button></div>
    <table class="w-full">
      <thead><tr><th class="th">時間</th><th class="th">帳號</th><th class="th">動作</th><th class="th">對象</th><th class="th">內容</th></tr></thead>
      <tbody><tr v-for="l in logs" :key="l.id"><td class="td whitespace-nowrap">{{ fmt(l.at) }}</td><td class="td">{{ l.actor }}</td><td class="td">{{ l.action }}</td>
        <td class="td">{{ l.target_type }} {{ l.target_id }}</td><td class="td text-xs text-slate-500 break-all">{{ l.detail }}</td></tr></tbody>
    </table>
  </div>
</template>
