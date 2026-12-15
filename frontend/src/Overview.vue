<script setup lang="ts">
import { computed, defineAsyncComponent, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Activity, ArrowDownToLine, ArrowRight, Building2, ChartNoAxesCombined, CircleCheck, Database,
  DoorOpen, ExternalLink, FileCheck2, House, Layers3, RefreshCw } from 'lucide-vue-next'
import { colors, digits, jobStatus, source, statuses, timestamp, useWorkspace, type Row } from './state'
import { planLocation } from './hanfengNavigation'

const PlanMap = defineAsyncComponent(() => import('./PlanMap.vue'))
const Chart = defineAsyncComponent(() => import('./Chart.vue'))
const props = defineProps<{ view: string; id?: string }>()
const ws = useWorkspace()
const router = useRouter()
const route = useRoute()
const stats = ref<Row>({})
const details = ref<Row>({})
const buildings = ref<Row[]>([])
const permits = ref<Row[]>([])
const trend = ref<Row[]>([])
const areas = ref<Row[]>([])
const recent = ref<Row[]>([])
const inventory = ref<Row>({})
const range = ref(30)
const start = ref('')
const end = ref('')
const usage = ref('住宅')
const tab = ref('概览')
const error = ref('')
const loading = ref(true)
const focus = computed(() => props.view === 'focus')
const project = computed(() => props.view === 'project')
const filters = computed(() => ({ focus: focus.value, project_id: props.id }))
const title = computed(() => project.value ? details.value.name || '备案项目' : focus.value ? '汉风文旅产业园' :
  props.view === 'inventory' ? '库存分析' : '数据总览')
const observed = computed(() => Boolean(project.value ? details.value.last_verified : stats.value.covered))
const baselineOnly = computed(() => trend.value.length === 1 && trend.value.every(p => !p.new && !p.filed && !p.reavailable))
const showPlan = computed(() => focus.value && ws.mode === 'demo')
const tabs = computed(() => ['概览', ...(showPlan.value ? ['规划图'] : []), '楼栋','销控表','销售趋势','面积分析','预售许可证','房源变化'])
watch([() => route.query.view,showPlan], ([view,enabled]) => {
  if (view === 'plan' && enabled) tab.value = '规划图'
  else if (tab.value === '规划图') tab.value = '概览'
}, {immediate:true})
function selectTab(next: string) {
  if (next === '销控表') { matrix(buildings.value[0]?.id); return }
  tab.value = next
  if (next === '规划图') router.replace({query:{ ...route.query, view:'plan' }})
  else if (route.query.view === 'plan') router.replace({query:{ ...route.query, view:undefined }})
}

let generation = 0
async function load() {
  const current = ++generation
  loading.value = true; error.value = ''
  try {
    const basic = project.value ? '/projects/'+props.id : ''
    const [snapshot, records, history, distribution, info, certificates, changes, inv] = await Promise.all([
      ws.api(basic ? basic+'/statistics' : '/analytics/dashboard', {focus:focus.value,usage:usage.value}),
      ws.api(basic ? basic+'/buildings' : '/buildings', {focus:focus.value}),
      ws.api('/analytics/trends', {...filters.value,days:range.value,start:start.value,end:end.value}),
      ws.api('/analytics/area-distribution', filters.value),
      basic ? ws.api(basic) : Promise.resolve({}),
      ws.api(basic ? basic+'/permits' : '/permits',{focus:focus.value}),
      ws.api(basic ? basic+'/changes' : '/changes',{focus:focus.value,days:30,limit:8}),
      props.view==='inventory' ? ws.api('/analytics/inventory',filters.value) : Promise.resolve({})
    ])
    if (current !== generation) return
    if (focus.value && records.length) {
      info.developer = [...new Set(records.map((record: Row) => record.developer).filter(Boolean))].join('、')
      info.address = [...new Set(records.map((record: Row) => record.address).filter(Boolean))].slice(0, 2).join('；')
    }
    stats.value=snapshot; buildings.value=records; trend.value=history; areas.value=distribution
    details.value=info; permits.value=certificates; recent.value=changes.items; inventory.value=inv
  } catch (err) { if (current === generation) error.value = String((err as Error).message) }
  finally { if (current === generation) loading.value = false }
}
watch([() => ws.mode, () => ws.revision, () => props.id, range, usage], load, {immediate:true})

const metric = computed(() => [
  {label:'已覆盖住宅',value:observed.value?stats.value.total:null,unit:'套',hint:project.value ? '公开销控表住宅记录' :
    stats.value.projects ? `${digits(stats.value.covered)} / ${digits(stats.value.projects)} 条备案记录已覆盖` : '公开销控表住宅记录',icon:House,color:'blue',to:'projects'},
  {label:'当前可售',value:observed.value?stats.value.available:null,unit:'套',hint:'来源标记为可售',icon:DoorOpen,color:'green',to:'matrix'},
  {label:'已签约或备案',value:observed.value?stats.value.signed:null,unit:'套',hint:`其中已备案 ${digits(stats.value.filed)} 套`,icon:FileCheck2,color:'violet',to:'changes'},
  {label:'网签备案率',value:stats.value.rate,unit:'%',hint:'已签约及备案 ÷ 已覆盖',icon:ChartNoAxesCombined,color:'orange',to:'inventory'},
])
const legend = computed(() => Object.entries(stats.value.statuses || {}).map(([key,value]) => ({
  key, name:statuses[key]||key, value, itemStyle:{color:colors[key]||'#94a3b8'}
})).sort((a,b) => Number(b.value)-Number(a.value)))
const pie = computed(() => ({
  tooltip:{trigger:'item',formatter:'{b} · {c} 套（{d}%）',confine:true},
  series:[{type:'pie',radius:['69%','89%'],center:['50%','51%'],label:{show:false},
    itemStyle:{borderWidth:2,borderColor: ws.theme === 'dark' ? '#1b202b' : '#fff',borderRadius:3},data:legend.value}]
}))
const line = computed(() => ({
  color:['#2563eb','#23aa78','#b786e0'],tooltip:{trigger:'axis',confine:true},
  grid:{left:46,right:20,top:23,bottom:37},
  xAxis:{type:'category',boundaryGap:false,data:trend.value.map(point=>point.day.slice(5).replace('-','/')),
    axisLine:{lineStyle:{color:'#9ca9bc'}},axisLabel:{color:'#75839b'},axisTick:{show:false}},
  yAxis:{type:'value',minInterval:1,axisLabel:{color:'#75839b'},splitLine:{lineStyle:{color:'rgba(133,150,175,.22)',type:'dashed'}}},
  series:[
    {name:'新增观察网签',type:'line',smooth:true,showSymbol:true,symbolSize:7,lineStyle:{width:3},data:trend.value.map(point=>point.new_signed),areaStyle:{opacity:.06}},
    {name:'新增观察备案',type:'line',smooth:true,showSymbol:true,symbolSize:6,data:trend.value.map(point=>point.filed)},
    {name:'重新可售',type:'line',smooth:true,showSymbol:true,symbolSize:6,data:trend.value.map(point=>point.reavailable)}
  ]}))
const areaChart = computed(() => ({
  color:['#2563eb','#22c55e'],legend:{textStyle:{color:'#74839a'}}, tooltip:{trigger:'axis',confine:true},
  grid:{left:48,right:16,bottom:35,top:45},xAxis:{type:'category',data:areas.value.map(a=>a.label),axisLabel:{color:'#75839b'}},
  yAxis:{type:'value',axisLabel:{color:'#75839b'},minInterval:1},
  series:[{name:'总量',type:'bar',data:areas.value.map(a=>a.total)},{name:'可售',type:'bar',data:areas.value.map(a=>a.available)}]
}))
function matrix(id?: string, target?: {room?:string;floor?:string;day?:string}) {
  router.push({name:'matrix',query:id ? {building:id,...target} : {}})
}
async function crawl() {
  try {
    await ws.api('/crawl/jobs',{},'POST',{kind: project.value?'project':'focus',target:props.id||''})
    ws.notice='采集任务已启动'; ws.changed(); router.push({name:'crawl'})
  } catch (err) { ws.notice=(err as Error).message }
}
async function report() {
  try { await ws.download('/export/report',{project_id:props.id},'购房观察报告.pdf') }
  catch (err) { ws.notice=(err as Error).message }
}
</script>

<template>
  <div class="workspace">
    <div class="page-header">
      <div>
        <div v-if="focus || project" class="breadcrumb"><RouterLink :to="{name:'projects'}">备案楼栋</RouterLink><span>/</span>{{focus?'重点监测':'备案详情'}}</div>
        <h1>{{title}}</h1>
        <p v-if="project || focus">{{details.address || '河南 · 永城'}}<span v-if="details.developer"> · {{details.developer}}</span></p>
        <p v-else>汉风文旅产业园公开备案、网签与库存观测</p>
      </div>
      <div class="page-actions">
        <button v-if="focus || project" class="button" @click="report"><ArrowDownToLine :size="16"/> 导出报告</button>
        <button v-if="ws.mode==='live'" class="button primary" @click="crawl"><RefreshCw :size="16"/> 采集{{project?'此项目':'汉风'}}</button>
        <button v-else class="button primary" @click="matrix()"><Layers3 :size="16"/>查看销控</button>
      </div>
    </div>
    <div v-if="error" class="error-bar">{{error}} <button class="link-button" @click="load">重试</button></div>
    <div v-if="project || focus" class="tabs" aria-label="项目视图">
      <button v-for="item in tabs" :key="item" :class="{active:item===tab}" @click="selectTab(item)">{{item}}</button>
      <a v-if="ws.mode==='live'" :href="details.url||source" target="_blank" rel="noopener" class="tabs-source">原始来源 <ExternalLink :size="13"/></a>
    </div>

    <PlanMap v-if="tab==='规划图' && showPlan" :buildings="buildings" :loading="loading" @matrix="matrix"/>
    <template v-if="tab==='概览'">
      <div class="scope-line">
        <span><i class="status-dot" :class="ws.status.source_state"></i>{{ws.mode==='demo'?'模拟观测': project ? '备案记录 '+details.id : focus ? '汉风公开备案记录' : '已覆盖的公开备案记录'}}
          <template v-if="ws.mode==='live' && ws.status.job?.state === 'running'"> · {{jobStatus.running}} {{ws.status.job.successful}} / {{ws.status.job.expected??'—'}}</template>
        </span>
        <label class="compact-select">统计用途 <select v-model="usage" aria-label="统计用途"><option>住宅</option><option value="">全部用途</option><option v-for="value in (stats.usage_values || []).filter((value:string)=>value!=='住宅')" :key="value">{{value}}</option></select></label>
      </div>
      <div class="kpi-grid">
        <RouterLink v-for="item in metric" :key="item.label" class="card kpi" :to="{name:item.to}">
          <div class="kpi-head"><span>{{item.label}}</span><span class="kpi-icon" :class="item.color"><component :is="item.icon" :size="18"/></span></div>
          <div class="kpi-value">{{digits(item.value)}}<span v-if="item.value!=null">{{item.unit}}</span></div>
          <div class="kpi-hint">{{item.hint}}</div>
        </RouterLink>
      </div>
      <div v-if="observed" class="overview-details">
        <span>楼栋 <strong>{{digits(stats.buildings??buildings.length)}}</strong></span>
        <span v-if="stats.seven!==undefined">近 7 天新增观察 <strong>{{digits(stats.seven)}}</strong></span>
        <span v-if="stats.thirty!==undefined">近 30 天新增观察 <strong>{{digits(stats.thirty)}}</strong></span>
        <span v-if="stats.recent_available!==undefined">近 30 天重新可售 <strong>{{digits(stats.recent_available)}}</strong></span>
        <span v-if="stats.watched!==undefined">已关注房源 <strong>{{digits(stats.watched)}}</strong></span>
      </div>
    </template>

    <div v-if="tab==='概览' || tab==='销售趋势'" class="analytics-grid">
      <section class="card panel trend-panel">
        <div class="panel-head"><div><h2>网签状态趋势</h2><p>按观测日期统计 · 最近有效快照</p></div>
          <div class="segments" aria-label="趋势时间范围"><button v-for="option in [7,30,90]" :key="option"
            :class="{selected: range===option && !start && !end}" @click="start='';end='';range=option;load()">{{option}} 天</button></div>
        </div>
        <div v-if="tab==='销售趋势'" class="range-control"><label>开始 <input type="date" v-model="start"></label><label>结束 <input type="date" v-model="end"></label><button class="button small" @click="load">查看</button></div>
        <Chart v-if="trend.length && !baselineOnly" :option="line" label="新增观察网签、备案与重新可售趋势"/>
        <div v-else-if="baselineOnly" class="chart-empty"><Activity :size="28"/><strong>已建立首日观察基线</strong><p>{{trend[0].day}} · {{trend[0].covered_buildings}} 栋楼有有效快照</p></div>
        <div v-else class="chart-empty"><Activity :size="28"/><strong>{{loading?'正在读取快照':'当前时段暂无有效快照'}}</strong><p>成功采集后将在这里显示观察记录</p></div>
        <div class="chart-caption"><span><i class="swatch" style="background:#2563eb"></i>新增观察网签</span><span><i class="swatch" style="background:#23aa78"></i>新增观察备案</span><span><i class="swatch" style="background:#b786e0"></i>重新可售</span></div>
      </section>
      <section class="card panel distribution-panel">
        <div class="panel-head"><div><h2>房源状态分布</h2><p>已覆盖{{usage||'全部用途'}}房源的当前状态</p></div><Layers3 :size="19" class="muted"/></div>
        <div v-if="legend.length" class="donut"><Chart :option="pie" label="当前房源状态环形图"/><div class="donut-number"><strong>{{digits(stats.total)}}</strong><small>公开房源</small></div></div>
        <div v-else class="chart-empty compact"><Database :size="26"/><span>暂无有效房源</span></div>
        <div class="donut-legend"><div v-for="item in legend" :key="item.key"><i class="swatch" :style="{background:item.itemStyle.color}"></i><span>{{item.name}}</span><strong>{{digits(Number(item.value))}}</strong></div></div>
      </section>
    </div>

    <div v-if="view==='inventory'" class="card panel">
      <div class="panel-head"><div><h2>库存与观测</h2><p>去化周期使用超过 30 天的连续同口径观测</p></div></div>
      <div class="inline-metrics"><span>可售住宅 <strong>{{digits(inventory.available)}}</strong></span><span>近 30 天净网签 <strong>{{digits(inventory.net_30_days)}}</strong></span><span>估算去化周期 <strong>{{inventory.estimated_months==null?'待积累':inventory.estimated_months+' 个月'}}</strong></span></div>
    </div>

    <section v-if="tab==='面积分析'" class="card panel"><div class="panel-head"><div><h2>住宅面积分布</h2><p>按建筑面积统计已覆盖住宅</p></div></div><Chart v-if="areas.length" :option="areaChart" label="住宅房源与可售面积段分布"/><div v-else class="empty">暂无有效住宅记录</div></section>

    <section v-if="tab==='概览' || tab==='楼栋'" class="card panel building-panel">
      <div class="panel-head"><div><h2>楼栋销售概况</h2><p>按备案记录列出已取得有效销控表的楼栋</p></div>
        <button class="button small" @click="tab==='概览'?tab='楼栋':matrix()">{{tab==='概览'?'全部楼栋':'电子销控'}} <ArrowRight :size="15"/></button></div>
      <div class="table-wrap" v-if="buildings.length">
        <table><thead><tr><th>楼栋</th><th>总楼层</th><th>住宅</th><th>当前可售</th><th>已签约／备案</th><th>网签备案率</th><th>操作</th></tr></thead>
          <tbody><tr v-for="row in (tab==='概览'?buildings.slice(0,8):buildings)" :key="row.id"><td><span class="table-name"><Building2 :size="16"/>{{row.name}}</span></td><td>{{row.floors??'—'}}</td><td>{{digits(row.homes)}}</td><td><span class="green-text">{{digits(row.available)}}</span></td><td>{{digits(row.signed)}}</td>
            <td><span v-if="row.homes" class="mini-rate"><i><b :style="{width:(100*row.signed/row.homes)+'%'}"></b></i>{{digits(100*row.signed/row.homes)}}%</span><span v-else>—</span></td>
            <td><div class="inline-actions">
              <button class="link-button" @click="matrix(row.id)">查看销控 <ArrowRight :size="13"/></button>
              <RouterLink v-if="ws.mode==='demo' && planLocation(row.name)" class="link-button" :to="planLocation(row.name)!">规划图定位</RouterLink>
            </div></td></tr></tbody></table>
      </div><div v-else class="empty"><Building2 :size="28"/><strong>{{loading?'正在读取楼栋':'暂无已采集楼栋'}}</strong><p>可以在数据采集查看进度或公开来源。</p></div>
    </section>

    <section v-if="tab==='预售许可证'" class="card panel">
      <div class="panel-head"><div><h2>预售许可证</h2><p>来自备案记录的公开许可证</p></div></div>
      <div class="table-wrap" v-if="permits.length"><table><thead><tr><th>许可证编号</th><th>发证日期</th><th>批准范围</th><th>关联楼栋</th><th>来源</th></tr></thead>
        <tbody><tr v-for="item in permits" :key="item.id"><td>{{item.number}}</td><td>{{item.issued||'未公开'}}</td><td>{{item.scope||'未公开'}}</td><td>{{item.buildings||'见备案详情'}}</td><td><a :href="item.url" target="_blank" rel="noopener">原始页面</a></td></tr></tbody></table></div>
      <div v-else class="empty">当前无已核实的预售许可证</div>
    </section>

    <section v-if="tab==='概览' || tab==='房源变化'" class="card panel">
      <div class="panel-head"><div><h2>近期房源变化</h2><p>近 30 天已保存的状态观测</p></div><RouterLink class="button small" :to="{name:'changes'}">查看动态 <ArrowRight :size="15"/></RouterLink></div>
      <div v-if="recent.length" class="table-wrap"><table><thead><tr><th>房源</th><th>变化前</th><th>变化后</th><th>发现时间</th></tr></thead>
        <tbody><tr v-for="item in recent" :key="item.id"><td><button class="link-button" @click="ws.openRoom(item.room_id)">{{item.building}} · {{item.number}}</button></td><td>{{item.previous_label}}</td><td>{{item.current_label}}</td><td>{{timestamp(item.at)}}</td></tr></tbody></table></div>
      <div v-else class="empty"><CircleCheck :size="26"/><strong>暂无已观察到的变化</strong><p>首次有效采集建立观察基线，后续采集将记录新增变化。</p></div>
    </section>
  </div>
</template>
