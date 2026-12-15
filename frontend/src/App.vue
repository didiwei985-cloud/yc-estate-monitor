<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Activity, Bell, Building2, Calculator, ChartNoAxesCombined, ChevronDown, CircleHelp, ClipboardList,
  Database, Grid2X2, House, Layers3, LayoutDashboard, Menu, Moon, PanelTop, RefreshCw, Search, Settings,
  SlidersHorizontal, Star, Sun, X } from 'lucide-vue-next'
import { useWorkspace, timestamp, type Row } from './state'
import RoomDrawer from './RoomDrawer.vue'

const ws = useWorkspace()
const route = useRoute()
const router = useRouter()
const openMenu = ref(false)
const search = ref(false)
const term = ref('')
const input = ref<HTMLInputElement>()
const hits = ref<{ projects: Row[]; rooms: Row[] }>({ projects: [], rooms: [] })
const history = ref<string[]>(JSON.parse(localStorage.getItem('estate-search-history') || '[]'))
const searchError = ref('')
const busy = ref(false)
const nav = [
  { label: '总览', links: [
    ['overview','数据总览',LayoutDashboard], ['projects','备案楼栋',Building2], ['focus','汉风文旅产业园',House],
    ['matrix','电子销控',Grid2X2], ['changes','网签动态',Activity], ['inventory','库存分析',ChartNoAxesCombined],
  ] },
  { label:'购房工具',links:[
    ['match','智能选房',SlidersHorizontal], ['compare','房源对比',Layers3], ['prices','价格记录',ClipboardList],
    ['budget','购房预算',Calculator], ['negotiation','议价参考',CircleHelp], ['saved','我的收藏',Star]
  ] },
  { label:'系统',links:[
    ['notifications','消息通知',Bell], ['crawl','数据采集',Database], ['settings','系统设置',Settings]
  ]}
] as const
const mobile = [['overview','首页',LayoutDashboard],['projects','楼盘',Building2],['match','选房',SlidersHorizontal],
  ['changes','动态',Activity],['settings','我的',PanelTop]] as const
const statusText = computed(() => ({demo:'演示模式',online:'公开数据已接入',pending:'等待采集',error:'来源有异常'}[ws.status.source_state as string] || '正在连接'))
let statusTimer: ReturnType<typeof setInterval>
let toastTimer: ReturnType<typeof setTimeout>
let searchTimer: ReturnType<typeof setTimeout>
let searchGeneration = 0
let touchStart: number | null = null
function captureStart(event: TouchEvent) { touchStart = window.scrollY <= 0 ? event.touches[0]?.clientY ?? null : null }
function captureEnd(event: TouchEvent) {
  const y = event.changedTouches[0]?.clientY
  if (touchStart !== null && y !== undefined && y - touchStart > 95 && !ws.room && !search.value) ws.changed()
  touchStart = null
}

function key(event: KeyboardEvent) {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') { event.preventDefault(); showSearch() }
  if (event.key === 'Escape') {
    if (search.value) search.value = false
    else if (ws.room) ws.room = ''
    else openMenu.value = false
  }
}
function showSearch() {
  search.value = true
  setTimeout(() => input.value?.focus(), 30)
}
function remember() {
  if (!term.value.trim()) return
  history.value = [term.value.trim(), ...history.value.filter(item => item !== term.value.trim())].slice(0, 6)
  localStorage.setItem('estate-search-history', JSON.stringify(history.value))
}
function fullSearch() { remember(); search.value = false; router.push({ name: 'projects', query: { q: term.value.trim() } }) }
function selectRoom(id: string) { remember(); search.value = false; ws.openRoom(id) }
function selectProject(id: string) { remember(); search.value = false; router.push({name:'project',params:{id}}) }
watch([term, search, () => ws.mode], () => {
  clearTimeout(searchTimer)
  const generation = ++searchGeneration
  const q = term.value.trim()
  hits.value = {projects: [], rooms: []}
  searchError.value = ''
  if (!search.value || !q) return
  searchTimer = setTimeout(async () => {
    try {
      const [projects, rooms] = await Promise.all([ws.api('/projects',{q,limit:5}), ws.api('/rooms',{q,limit:8})])
      if (generation === searchGeneration) hits.value = {projects:projects.items,rooms:rooms.items}
    } catch {
      if (generation === searchGeneration) searchError.value = '搜索暂不可用'
    }
  }, 230)
})
watch(() => route.fullPath, () => { openMenu.value = false })
watch(() => ws.mode, () => {
  if (route.name === 'project') router.replace({name:'projects'})
})
watch(() => ws.notice, (value) => {
  clearTimeout(toastTimer)
  if (value) toastTimer = setTimeout(() => { ws.notice = '' }, 3600)
})
async function refresh() {
  busy.value = true
  await ws.refresh()
  ws.revision++
  busy.value = false
}
onMounted(() => {
  ws.setTheme(ws.theme)
  ws.refresh()
  statusTimer = setInterval(async () => {
    const previous = ws.status.updated
    await ws.refresh()
    if (previous !== ws.status.updated) ws.revision++
  }, 25000)
  window.addEventListener('keydown', key)
})
onUnmounted(() => {
  clearInterval(statusTimer); clearTimeout(toastTimer); clearTimeout(searchTimer)
  window.removeEventListener('keydown', key)
})
</script>

<template>
  <div class="shell" @touchstart.passive="captureStart" @touchend.passive="captureEnd">
    <button v-if="openMenu" class="sidebar-scrim" aria-label="关闭菜单" @click="openMenu=false"></button>
    <aside class="sidebar" :class="{ 'sidebar-open': openMenu }">
      <RouterLink class="brand" :to="{name:'overview'}">
        <div class="brand-mark"><Building2 :size="22" :stroke-width="1.85" /></div>
        <span><strong>永城房产观察</strong><small>YC ESTATE MONITOR</small></span>
      </RouterLink>
      <nav aria-label="主导航">
        <div v-for="group in nav" :key="group.label" class="nav-group">
          <div class="nav-label">{{ group.label }}</div>
          <RouterLink v-for="[name,label,icon] in group.links" :key="name" :to="{name}" :class="{'router-link-active':name==='projects' && route.name==='project'}">
            <component :is="icon" :size="17" :stroke-width="1.8" /><span>{{label}}</span>
            <span v-if="name==='compare' && ws.comparison.length" class="nav-count">{{ws.comparison.length}}</span>
          </RouterLink>
        </div>
      </nav>
      <div class="sidebar-footer"><span class="foot-dot"></span> 河南省 · 永城市</div>
    </aside>

    <div class="main-shell">
      <header class="topbar">
        <button class="icon-button mobile-menu" aria-label="打开菜单" @click="openMenu=true"><Menu :size="21"/></button>
        <button class="global-search" @click="showSearch"><Search :size="16"/><span>搜索楼盘、楼栋、房号</span><kbd>⌘ K</kbd></button>
        <div class="top-actions">
          <span class="top-status"><i :class="ws.status.source_state"></i>{{statusText}}</span>
          <span v-if="ws.status.updated" class="top-time">{{timestamp(ws.status.updated)}}</span>
          <button class="icon-button" aria-label="刷新当前页面" title="刷新当前页面" @click="refresh"><RefreshCw :size="17" :class="{spin: busy}"/></button>
          <RouterLink class="icon-button top-notice" aria-label="消息中心" :to="{name:'notifications'}"><Bell :size="18"/></RouterLink>
          <button class="icon-button" aria-label="切换显示主题" :title="'当前主题：'+ws.theme" @click="ws.setTheme(ws.theme==='system'?'light':ws.theme==='light'?'dark':'system')">
            <Sun v-if="ws.theme==='dark'" :size="18"/><Moon v-else :size="17"/>
          </button>
          <label class="mode-picker"><span>{{ws.mode==='live'?'真实模式':'演示模式'}}</span><ChevronDown :size="13"/>
            <select aria-label="数据模式" :value="ws.mode" @change="ws.setMode(($event.target as HTMLSelectElement).value)"><option v-if="ws.status.allow_live" value="live">真实模式</option><option value="demo">演示模式</option></select>
          </label>
        </div>
      </header>
      <div v-if="ws.mode==='demo'" class="mode-banner">演示模式 · 当前房源及销售数据均为模拟数据</div>
      <div v-else-if="ws.status.stale" class="mode-banner warning">数据距上次有效采集已超过 12 小时。</div>
      <main id="main"><RouterView :key="ws.mode" /></main>
      <nav class="bottom-nav" aria-label="移动导航">
        <RouterLink v-for="[name,label,icon] in mobile" :key="name" :to="{name}"><component :is="icon" :size="20"/><span>{{label}}</span></RouterLink>
      </nav>
    </div>

    <Transition><div v-if="search" class="overlay search-overlay" @click.self="search=false">
      <section role="dialog" aria-modal="true" aria-label="全局搜索" class="search-dialog">
        <form class="search-entry" @submit.prevent="fullSearch"><Search :size="20"/><input ref="input" v-model="term" maxlength="120" placeholder="楼盘、楼栋、房号或许可证" aria-label="全局搜索关键词"><button type="button" class="icon-button" aria-label="关闭搜索" @click="search=false"><X :size="19"/></button></form>
        <div class="search-results">
          <p v-if="searchError" class="muted">{{searchError}}</p>
          <template v-if="!term && history.length"><div class="search-heading">最近搜索</div><button v-for="item in history" :key="item" @click="term=item"><Search :size="16"/> {{item}}</button></template>
          <p v-else-if="!term" class="muted">试试「汉风 9层」或「141㎡」</p>
          <template v-if="hits.projects.length"><div class="search-heading">备案项目</div><button v-for="item in hits.projects" :key="item.id" @click="selectProject(item.id)"><Building2 :size="16"/> {{item.name}}</button></template>
          <template v-if="hits.rooms.length"><div class="search-heading">房源</div><button v-for="item in hits.rooms" :key="item.id" @click="selectRoom(item.id)"><Grid2X2 :size="16"/> {{item.building_name}} · {{item.number}} <small>{{item.status_label}}</small></button></template>
        </div>
        <button v-if="term" class="search-all" @click="fullSearch">查看楼盘目录结果</button>
      </section>
    </div></Transition>
    <RoomDrawer v-if="ws.room" :key="ws.room+'-'+(ws.roomSnapshot?.last_verified||'live')"/>
    <Transition><div v-if="ws.notice" role="status" class="toast">{{ws.notice}}</div></Transition>
  </div>
</template>
