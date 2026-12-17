<script setup lang="ts">
import { ref } from 'vue'
import { useAuth } from '../store'
import { router } from '../router'
import { api } from '../api'
const auth = useAuth(), account = ref(''), password = ref(''), error = ref(''), dev = ref(false)
api('/health').then(h => dev.value = h.dev_login)
async function submit() {
  error.value = ''
  try { await auth.login(account.value, password.value); router.push('/') } catch (e: any) { error.value = e.message }
}
</script>

<template>
  <form class="card max-w-sm mx-auto mt-20 space-y-3" @submit.prevent="submit">
    <h1 class="text-lg font-bold">年報編製系統</h1>
    <p v-if="dev" class="text-xs text-red-600">開發模式：admin 建立的帳號若沒有設本機密碼，不驗密碼即可登入；有本機密碼的帳號仍要驗密碼。</p>
    <input v-model="account" class="input" placeholder="帳號（AD 或系統帳號）" autocomplete="username" required />
    <input v-model="password" class="input" type="password" placeholder="密碼" autocomplete="current-password" :required="!dev" />
    <p v-if="error" class="text-sm text-red-600">{{ error }}</p>
    <button class="btn w-full">登入</button>
    <p class="text-xs text-slate-500">還沒有帳號、忘記密碼或帳號被鎖定，請洽系統管理員。</p>
  </form>
</template>
