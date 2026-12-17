<script setup lang="ts">
import { ref } from 'vue'
import { api } from '../api'
import { useAuth } from '../store'
import { router } from '../router'
const auth = useAuth(), old = ref(''), pw = ref(''), pw2 = ref(''), error = ref(''), done = ref(false)
async function submit() {
  error.value = ''
  if (pw.value !== pw2.value) { error.value = '兩次輸入的新密碼不一樣'; return }
  try {
    auth.me = await api('/me/password', { body: { old_password: old.value, new_password: pw.value } })
    done.value = true
    old.value = pw.value = pw2.value = ''
    setTimeout(() => router.push('/'), 800)
  } catch (e: any) { error.value = e.message }
}
</script>

<template>
  <form class="card max-w-sm mx-auto mt-10 space-y-3" @submit.prevent="submit">
    <h1 class="font-bold">修改密碼</h1>
    <p v-if="auth.me?.must_change_pw" class="text-sm text-amber-700">管理員設定了你的密碼，請先改成只有你知道的密碼才能繼續使用。</p>
    <p v-if="auth.me && !auth.me.has_password" class="text-sm text-slate-600">你的帳號使用 AD 密碼登入，請在 AD 修改密碼。</p>
    <template v-else>
      <input v-model="old" class="input" type="password" placeholder="目前的密碼" autocomplete="current-password" required />
      <input v-model="pw" class="input" type="password" placeholder="新密碼（至少 8 個字元，含英文字母與數字）" autocomplete="new-password" minlength="8" required />
      <input v-model="pw2" class="input" type="password" placeholder="再輸入一次新密碼" autocomplete="new-password" required />
      <p v-if="error" class="text-sm text-red-600">{{ error }}</p>
      <p v-if="done" class="text-sm text-green-700">密碼已更新，其他裝置的登入已登出。</p>
      <button class="btn w-full">更新密碼</button>
    </template>
  </form>
</template>
