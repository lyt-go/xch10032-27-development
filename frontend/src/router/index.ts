import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'
import HydrologyDashboard from '@/views/HydrologyDashboard.vue'
import RetrievalSupplementView from '@/views/RetrievalSupplementView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    { path: '/dashboard', name: 'dashboard', component: HydrologyDashboard },
    // 公众服务下的查阅申请待补档办理入口（静态路径优先于 :moduleKey）
    { path: '/retrieval-supplement', name: 'retrieval-supplement', component: RetrievalSupplementView },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
