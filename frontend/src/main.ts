import { createApp } from 'vue'
import { createPinia } from 'pinia'
import { createRouter, createWebHistory } from 'vue-router'
import App from './App.vue'
import Workspace from './Workspace.vue'
import './style.css'

const names = {
  overview: '', projects: 'projects', focus: 'hanfeng', matrix: 'matrix', match: 'match',
  compare: 'compare', changes: 'changes', inventory: 'inventory', prices: 'prices',
  budget: 'budget', saved: 'saved', notifications: 'notifications', crawl: 'crawl', settings: 'settings',
  negotiation: 'negotiation'
}
const routes = Object.entries(names).map(([name, path]) => ({ path: '/' + path, name, component: Workspace }))
routes.push({ path: '/projects/:id', name: 'project', component: Workspace })
const router = createRouter({ history: createWebHistory(), routes, scrollBehavior: () => ({ top: 0 }) })
createApp(App).use(createPinia()).use(router).mount('#app')
if (import.meta.env.PROD && window.isSecureContext && 'serviceWorker' in navigator) {
  navigator.serviceWorker.register('/sw.js').catch(() => undefined)
}
