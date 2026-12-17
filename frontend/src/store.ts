import { defineStore } from 'pinia'
import { api } from './api'

export interface Me { account: string; name: string; roles: string[]; dev_login: boolean; has_password: boolean; must_change_pw: boolean }

export const useAuth = defineStore('auth', {
  state: () => ({ me: null as Me | null }),
  getters: { isAdmin: s => !!s.me?.roles.includes('admin'), isPm: s => !!s.me?.roles.includes('pm') },
  actions: {
    async load() { try { this.me = await api<Me>('/me') } catch { this.me = null } return this.me },
    async login(account: string, password: string) { this.me = await api<Me>('/auth/login', { body: { account, password } }) },
    async logout() { await api('/auth/logout', { method: 'POST' }); this.me = null },
  },
})
