<script setup lang="ts">
import { ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { api } from './api'
import { useAuth } from './store'
import { router } from './router'
const auth = useAuth(), route = useRoute(), todo = ref(0)
// 換頁時更新待簽數量
watch(() => [route.fullPath, auth.me?.account], async () => {
  todo.value = auth.me && !auth.me.must_change_pw ? await api('/inbox').then(b => b.todo.length + (b.reports?.length ?? 0)).catch(() => 0) : 0
}, { immediate: true })
const logout = async () => { await auth.logout(); router.push('/login') }
</script>

<template>
  <div v-if="auth.me?.dev_login" class="bg-red-600 text-white text-center text-sm py-1">開發用假登入（AUTH_DEV=1）：沒有連 AD、不驗密碼，不可用於正式環境</div>
  <header v-if="auth.me" class="bg-white border-b">
    <nav class="max-w-6xl mx-auto flex items-center gap-4 px-4 py-2 text-sm">
      <RouterLink to="/" class="font-bold">年報編製系統</RouterLink>
      <RouterLink to="/" class="hover:underline">報告</RouterLink>
      <RouterLink to="/inbox" class="hover:underline">待簽<span v-if="todo" class="ml-1 rounded-full bg-red-600 text-white px-1.5 text-xs">{{ todo }}</span></RouterLink>
      <RouterLink to="/account/proxies" class="hover:underline">代理人</RouterLink>
      <template v-if="auth.isAdmin">
        <RouterLink to="/admin/users" class="hover:underline">帳號管理</RouterLink>
        <RouterLink to="/admin/templates" class="hover:underline">範本</RouterLink>
        <RouterLink to="/admin/flows" class="hover:underline">簽核路線</RouterLink>
        <RouterLink to="/admin/mail" class="hover:underline">郵件</RouterLink>
        <RouterLink to="/admin/audit" class="hover:underline">稽核</RouterLink>
      </template>
      <span class="ml-auto text-slate-500">{{ auth.me.name }}（{{ auth.me.roles.map(r => r === 'pm' ? '專案經理' : r).join('、') || '一般使用者' }}）</span>
      <RouterLink v-if="auth.me.has_password" to="/account/password" class="hover:underline">修改密碼</RouterLink>
      <button class="btn-ghost" @click="logout">登出</button>
    </nav>
  </header>
  <main class="max-w-6xl mx-auto p-4"><RouterView /></main>
</template>
