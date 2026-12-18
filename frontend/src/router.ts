import { createRouter, createWebHistory } from 'vue-router'
import { useAuth } from './store'

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/login', component: () => import('./pages/Login.vue'), meta: { public: true } },
    { path: '/', component: () => import('./pages/Reports.vue') },
    { path: '/reports/:id', component: () => import('./pages/ReportDetail.vue'), props: true },
    { path: '/sections/:id', component: () => import('./pages/SectionEdit.vue'), props: true },
    { path: '/inbox', component: () => import('./pages/Inbox.vue') },
    { path: '/account/proxies', component: () => import('./pages/Proxies.vue') },
    { path: '/account/password', component: () => import('./pages/ChangePassword.vue') },
    { path: '/admin/users', component: () => import('./pages/AdminUsers.vue'), meta: { admin: true } },
    { path: '/admin/templates', component: () => import('./pages/AdminTemplates.vue'), meta: { admin: true } },
    { path: '/admin/flows', component: () => import('./pages/AdminFlows.vue'), meta: { admin: true } },
    { path: '/admin/mail', component: () => import('./pages/AdminMail.vue'), meta: { admin: true } },
    { path: '/admin/audit', component: () => import('./pages/AdminAudit.vue'), meta: { admin: true } },
  ],
})

router.beforeEach(async to => {
  const auth = useAuth()
  if (!auth.me && !to.meta.public) await auth.load()
  if (!auth.me && !to.meta.public) return '/login'
  if (auth.me?.must_change_pw && to.path !== '/account/password') return '/account/password'
  if (to.meta.admin && !auth.isAdmin) return '/'
})
