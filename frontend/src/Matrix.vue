<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowDownToLine, Building2, ExternalLink, Grid2X2, Maximize2, Search, Star, X } from 'lucide-vue-next'
import MatrixElevation from './MatrixElevation.vue'
import { buildHanfengElevation } from './hanfengElevation'
import { planLocation, roomRouteTarget } from './hanfengNavigation'
import { digits, statuses, timestamp, useWorkspace, type Row } from './state'
import { roomFloorLabel, withRoomPosition } from './roomPosition'

const ws = useWorkspace()
const route = useRoute()
const router = useRouter()
const routeTarget = computed(() => roomRouteTarget(route.query))
const buildings = ref<Row[]>([])
const building = ref('')
const result = ref<Row>({items:[]})
const saved = ref<Row[]>([])
const q = ref('')
const unit = ref('')
const level = ref('')
const status = ref('')
const usage = ref('')
const areaMin = ref<number|string>('')
const areaMax = ref<number|string>('')
const day = ref('')
const customDay = ref(false)
const fromDay = ref('')
const compare = ref<Row>({items:[]})
const favorite = ref(false)
const changes = ref(false)
const raw = ref(false)
const fullscreen = ref(false)
const error = ref('')
const loading = ref(true)
const selectedRoomId = ref('')
const preferredView = ref<'elevation' | 'table'>('elevation')
const selectedDate = computed({
  get: () => day.value,
  set: value => {
    if (value === 'custom') customDay.value = true
    else day.value = value
  },
})
let generation = 0

async function list() {
  try {
    buildings.value = await ws.api('/buildings')
    const value = String(route.query.building||'')

    building.value = buildings.value.some(b => b.id===value) ? value : buildings.value.some(b => b.id===building.value) ?
      building.value : buildings.value[0]?.id || ''
    if (!building.value) loading.value=false
  } catch (err) { loading.value=false; error.value=(err as Error).message }
}
async function load() {
  if (!building.value) {result.value={items:[]};return}
  const current=++generation
  loading.value=true;error.value=''
  try {
    const path='/buildings/'+building.value
    const [data,snapshots,before]=await Promise.all([ws.api(path+'/matrix',{day:day.value}),ws.api(path+'/snapshots'),
      fromDay.value ? ws.api(path+'/matrix',{day:fromDay.value}) : Promise.resolve({items:[]})])
    if (current!==generation) return
    result.value=data;saved.value=snapshots;compare.value=before
  } catch (err) { if (current===generation) error.value=(err as Error).message }
  finally { if (current===generation) loading.value=false }
}
watch([() => ws.mode, () => route.query.building], () => {
  day.value=routeTarget.value.day ?? '';customDay.value=false;fromDay.value='';result.value={items:[]};void list()
}, {immediate:true})
watch(() => routeTarget.value.day, value => {day.value=value ?? ''})
watch(() => ws.revision, () => {void list();void load()})
watch([building,day,fromDay],load)
watch([building,day],()=> {selectedRoomId.value=''})
watch(building, () => {
  unit.value='';level.value='';usage.value=''
  if (building.value && route.query.building !== building.value) void router.replace({query:{building:building.value}})
})
const listedBuilding = computed(() => buildings.value.find(item=>item.id===result.value.building?.id))
const rooms = computed(() => (result.value.items as Row[]).map(row=>withRoomPosition(row,result.value.building?.floors)))
const elevation = computed(() => buildHanfengElevation(result.value.building?.name ?? '', rooms.value))
const graphCheckedAt = computed(() => {
  const checked = new Set(rooms.value.map(room=>room.graph_position?.at))
  return checked.size===1 ? [...checked][0] : null
})
const units = computed(() => [...new Set(rooms.value.map(row=>row.unit).filter(Boolean))].sort((a,b)=>String(a).localeCompare(String(b),'zh-CN',{numeric:true})) as string[])
const uses = computed(() => [...new Set<string>(rooms.value.map(row=>row.usage).filter(Boolean))])
const availableByUse = computed(() => uses.value.map(use => ({
  use, count: rooms.value.filter(row=>row.usage===use && row.status==='AVAILABLE').length,
})).sort((a,b)=>Number(b.use==='住宅')-Number(a.use==='住宅')||a.use.localeCompare(b.use,'zh-CN')))
function floorLabel(room: Row) {
  return roomFloorLabel(room) ?? '楼层待核实'
}
const floorGroups = computed(() => {
  const groups = new Map<string,Row[]>()
  for (const room of rooms.value) {
    const key = floorLabel(room)
    const entries = groups.get(key) ?? []
    entries.push(room)
    groups.set(key,entries)
  }
  return [...groups].sort(([,a],[,b]) => {
    const ao = a[0].graph_position?.floor_order, bo = b[0].graph_position?.floor_order
    if (ao != null && bo != null) return ao-bo
    return (b[0].floor ?? 0)-(a[0].floor ?? 0)
  })
})
const totals = computed(() => {
  const entries = rooms.value
  const count = (state:string) => entries.filter(row=>row.status===state).length
  const signed=count('SIGNED'), filed=count('FILED'), sold=count('SOLD')
  const confirmed=entries.filter(row=>row.status==='SIGNED' && signingEvidence(row)).length
  return {total:entries.length,closed:signed+filed+sold,signed,filed,sold,confirmed}
})
function signingEvidence(room: Row) {
  return room.detail_sale_raw ? '单套详情' : room.graph_status?.label === '已签约' ? '图形销控' : ''
}
function roomColorStatus(room: Row) {
  if (room.restriction && room.restriction !== 'CLEAR') return room.restriction
  return raw.value && signingEvidence(room) ? 'SOLD' : room.status
}
function roomStatusText(room: Row) {
  return (raw.value ? room.raw : room.restriction && room.status==='UNKNOWN' ? statuses[room.restriction] : room.status_label)||'待核实'
}
function chooseRoom(room: Row) {
  selectedRoomId.value=room.id
  ws.openRoom(room.id, day.value ? room : undefined, elevation.value?.positions.get(room.id))
}
const legend = computed(() => {
  const present = new Set(rooms.value.map(roomColorStatus))
  return Object.entries(statuses).filter(([code]) => present.has(code))
})
const previous = computed(() => new Map(compare.value.items.map((row:Row)=>[row.id,row])))
function different(row: Row) {
  const before=previous.value.get(row.id) as Row|undefined
  const sameListSale = before?.raw === '已售' && row.raw === '已售' && (signingEvidence(before) || signingEvidence(row))
  const correctedAlias = sameListSale && [before?.status,row.status].every(value=>value==='SOLD'||value==='SIGNED')
  return Boolean(compare.value.snapshot && ((before?.status!==row.status && !correctedAlias) || before?.restriction!==row.restriction||before?.mortgage!==row.mortgage))
}
const displayed = computed(() => rooms.value.filter((row:Row)=>
  (!q.value || row.number.includes(q.value)) && (!unit.value || row.unit===unit.value) &&
  (!level.value || level.value===floorLabel(row)) && (!usage.value || usage.value===row.usage) &&
  (!status.value || row.status===status.value || row.restriction===status.value) &&
  (areaMin.value==='' || (row.area!==null && row.area>=Number(areaMin.value))) &&
  (areaMax.value==='' || (row.area!==null && row.area<=Number(areaMax.value))) &&
  (!favorite.value||row.watched) && (!changes.value||(fromDay.value ? different(row) : row.recent))))
const visibleRooms = computed(() => new Set<string>(displayed.value.map(room=>room.id)))
const plan = computed(() => {
  if (ws.mode !== 'demo') return null
  const selected = rooms.value.find(room => room.id === selectedRoomId.value && visibleRooms.value.has(room.id))
  return planLocation(result.value.building?.name, selected, level.value, day.value)
})
watch([() => routeTarget.value.room, () => routeTarget.value.floor, () => result.value.building?.id, () => result.value.snapshot?.id],
  ([roomId,requestedFloor]) => {
    if (result.value.building?.id !== route.query.building || (!roomId && !requestedFloor)) return
    const room = roomId ? rooms.value.find(item => item.id === roomId) : undefined
    const floor = room ? roomFloorLabel(room) : requestedFloor
    if (floor && floorGroups.value.some(([label]) => label === floor)) level.value=floor
    if (room) {
      selectedRoomId.value=room.id
      preferredView.value=elevation.value?.positions.has(room.id) ? 'elevation' : 'table'
    }
  }, {flush:'post'})
const layoutMatches = computed(() => displayed.value.filter(room=>elevation.value?.positions.has(room.id)))
const noLayoutMatches = computed(() => Boolean(displayed.value.length && !layoutMatches.value.length))
const activeView = computed(() => elevation.value && !noLayoutMatches.value ? preferredView.value : 'table')
const otherRecords = computed(() => displayed.value.length - layoutMatches.value.length)
const hasFilters = computed(() => Boolean(q.value || unit.value || level.value || status.value || usage.value ||
  areaMin.value!=='' || areaMax.value!=='' || favorite.value || changes.value))
function resetFilters() {
  q.value='';unit.value='';level.value='';status.value='';usage.value=''
  areaMin.value='';areaMax.value='';favorite.value=false;changes.value=false
}
const grouped = computed(() => floorGroups.value.map(([floor,entries])=>[
    floor,entries.filter(room=>visibleRooms.value.has(room.id)).sort((a,b)=>{
      const ap=a.graph_position, bp=b.graph_position
      if (ap && bp) return ap.row_order-bp.row_order || ap.column_order-bp.column_order
      return String(a.unit??'').localeCompare(String(b.unit??''),'zh-CN',{numeric:true}) ||
        a.number.localeCompare(b.number,'zh-CN',{numeric:true})
    }),
  ] as const).filter(([,entries])=>entries.length))
const graphLayout = (entries: Row[]) => displayed.value.length===rooms.value.length && entries.every(room=>room.graph_position)
const removed = computed(() => {
  const ids = new Set(result.value.items.map((row:Row)=>row.id))
  return result.value.snapshot && compare.value.snapshot ? compare.value.items.filter((row:Row)=>!ids.has(row.id)) : []
})
const localDays = computed(() => [...new Set(saved.value.map(item=>new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date(item.at))))])
function closeCustomDate() {
  if (!localDays.value.includes(day.value)) day.value=''
  customDay.value=false
}
</script>

<template>
  <div class="workspace" :class="{'matrix-full': fullscreen}">
    <div class="page-header"><div><h1>电子销控</h1><p>按楼栋、楼层和房号查看公开房源</p></div>
      <div class="page-actions" v-if="building"><a class="button" :href="ws.endpoint('/export/rooms',{format:'xlsx',building_id:building,day})"><ArrowDownToLine :size="16"/> 导出销控表</a><button class="button" @click="fullscreen=!fullscreen"><component :is="fullscreen?X:Maximize2" :size="16"/> {{fullscreen?'退出全屏':'全屏'}}</button></div>
    </div>
    <div v-if="error" class="error-bar">{{error}} <button class="link-button" @click="list();load()">重试</button></div>
    <section v-if="buildings.length" class="card panel matrix-panel">
      <div class="panel-head"><div><h2><Building2 :size="20"/> {{result.building?.name || '选择楼栋'}}</h2><p>{{result.building?.floors ? result.building.floors+' 层 · ' : ''}}最近有效快照 {{timestamp(result.snapshot?.at||result.building?.last_verified)}}</p>
        <p v-if="graphCheckedAt">图形销控核验 {{timestamp(graphCheckedAt)}}</p></div>
        <select class="control building-picker" v-model="building" aria-label="楼栋"><option v-for="item in buildings" :key="item.id" :value="item.id">{{item.name}} · {{item.homes}} 套住宅</option></select></div>
      <div v-if="totals.total" class="matrix-summary" aria-label="销控房源汇总">
        <span>记录 <strong>{{digits(totals.total)}}</strong></span>
        <span v-for="item in availableByUse" :key="item.use" class="summary-available">可售{{item.use==='其他' ? '其他用途' : item.use}} <strong>{{digits(item.count)}}</strong></span>
        <span>已售合计 <strong>{{digits(totals.closed)}}</strong></span>
        <small>状态明细 · 已签约 {{digits(totals.signed)}} · 已备案 {{digits(totals.filed)}} · 列表「已售」未细分 {{digits(totals.sold)}}</small>
      </div>
      <details v-if="totals.confirmed" class="matrix-status-note">
        <summary>销售状态说明</summary>
        <p>{{digits(totals.confirmed)}} 套在原站列表标为「已售」，经原站图形销控或单套详情核实为「已签约」。</p>
      </details>
      <div class="matrix-body">
        <aside class="matrix-controls" aria-label="筛选与来源">
          <div class="matrix-primary">
            <label class="matrix-room-search">房号
              <span class="matrix-search"><Search :size="15"/><input v-model="q" aria-label="筛选房号" placeholder="例如 901"></span>
            </label>
            <label>楼层
              <select class="control" v-model="level" aria-label="楼层"><option value="">全部楼层</option><option v-for="[floor] in floorGroups" :key="floor" :value="floor">{{floor}}</option></select>
            </label>
            <label>销售状态
              <select class="control" v-model="status" aria-label="销售状态"><option value="">全部状态</option><option v-for="[key,value] in Object.entries(statuses).filter(([key])=>!['MORTGAGED','CLEAR'].includes(key))" :key="key" :value="key">{{value}}</option></select>
            </label>
            <label v-if="uses.length>1">用途
              <select class="control" v-model="usage" aria-label="房源用途"><option value="">全部用途</option><option v-for="use in uses" :key="use" :value="use">{{use}}</option></select>
            </label>
            <div v-if="customDay" class="matrix-date">
              <label>快照日期<input class="control" aria-label="指定历史日期" type="date" v-model="day"></label>
              <button class="link-button" type="button" @click="closeCustomDate">返回快照列表</button>
            </div>
            <label v-else>快照日期
              <select class="control" v-model="selectedDate" aria-label="历史日期">
                <option value="">当前记录</option>
                <option v-for="d in localDays" :key="d" :value="d">{{d}}</option>
                <option value="custom">指定日期…</option>
              </select>
            </label>
          </div>
          <details class="matrix-more">
            <summary>更多筛选</summary>
            <div class="matrix-advanced">
              <label v-if="units.length">单元
                <select class="control" v-model="unit" aria-label="单元"><option value="">全部单元</option><option v-for="u in units" :key="u" :value="u">{{/^\d+$/.test(u) ? u+' 单元' : u}}</option></select>
              </label>
              <fieldset class="matrix-range">
                <legend>公示建筑面积（㎡）</legend>
                <input class="control" aria-label="最小公示建筑面积" type="number" min="0" placeholder="最小" v-model="areaMin">
                <input class="control" aria-label="最大公示建筑面积" type="number" min="0" placeholder="最大" v-model="areaMax">
              </fieldset>
              <label>对比日期<input class="control" aria-label="对比日期" type="date" v-model="fromDay"></label>
              <div class="matrix-checks">
                <label><input type="checkbox" v-model="favorite">仅收藏</label>
                <label><input type="checkbox" v-model="changes">仅变化</label>
                <label><input type="checkbox" v-model="raw">原始状态</label>
              </div>
            </div>
          </details>
          <button v-if="hasFilters" class="link-button matrix-reset" type="button" @click="resetFilters">清除筛选</button>
          <div v-if="result.building" class="source-link">
            <RouterLink v-if="plan" :to="plan">规划图定位</RouterLink>
            <template v-if="ws.mode==='live' && result.building">
              <a v-if="result.building.project_url||listedBuilding?.project_url" :href="result.building.project_url||listedBuilding?.project_url" target="_blank" rel="noopener">原站项目详情 <ExternalLink :size="12"/></a>
              <a v-if="result.building.url" :href="result.building.url" target="_blank" rel="noopener">原站房源列表 <ExternalLink :size="12"/></a>
            </template>
          </div>
        </aside>
        <div class="matrix-data">
          <div v-if="rooms.length" class="matrix-view-bar">
            <div v-if="elevation" class="segments" role="group" aria-label="销控视图">
              <button type="button" :class="{selected:activeView==='elevation'}" :aria-pressed="activeView==='elevation'" :disabled="noLayoutMatches" @click="preferredView='elevation'">楼层选房</button>
              <button type="button" :class="{selected:activeView==='table'}" :aria-pressed="activeView==='table'" @click="preferredView='table'">公示表<span v-if="otherRecords && activeView==='elevation'" class="matrix-view-extra">另含 {{otherRecords}} 条</span></button>
            </div>
            <span class="matrix-count" aria-live="polite">{{digits(activeView==='elevation' ? layoutMatches.length : displayed.length)}} 条</span>
          </div>
          <ul v-if="legend.length" class="matrix-legend" aria-label="房源状态图例">
            <li v-for="[code,label] in legend" :key="code" class="status-color" :class="code.toLowerCase()"><i aria-hidden="true"></i>{{label}}</li>
          </ul>
          <div v-if="day && !result.snapshot && !loading" class="empty"><Grid2X2 :size="26"/><strong>当日无有效快照</strong><button v-if="result.nearest" class="link-button" @click="day=result.nearest_day">查看最近成功快照 · {{timestamp(result.nearest.at)}}</button></div>
          <div v-else-if="!displayed.length" class="empty"><Grid2X2 :size="26"/><strong>{{loading?'正在读取公开房源':'没有符合条件的房源'}}</strong></div>
          <MatrixElevation v-else-if="activeView==='elevation' && elevation" :layout="elevation" :visible="visibleRooms" :selected-id="selectedRoomId"
            :status-text="roomStatusText" :status-color="roomColorStatus" @select="chooseRoom"/>
          <div v-else class="matrix-scroll" aria-label="房管公示销控表">
            <div class="matrix-row" v-for="[floor,rooms] in grouped" :key="floor">
              <div class="floor-label">{{floor}}</div>
              <div class="matrix-room-grid" :class="{'graph-layout':graphLayout(rooms)}">
                <button v-for="room in rooms" :key="room.id" class="room-tile status-color" :class="[roomColorStatus(room).toLowerCase(),{'tile-changed':different(room)||room.recent,'matrix-picked':selectedRoomId===room.id}]"
                  :style="{background:raw ? room.raw_color : undefined,gridRow:room.graph_position && room.graph_position.row_order+1,gridColumn:room.graph_position && room.graph_position.column_order+1}"
                  :title="signingEvidence(room) ? '原站列表：'+room.raw+' · '+signingEvidence(room)+'：已签约' : undefined" @click="chooseRoom(room)">
                  <strong>{{room.number}} <Star v-if="room.watched" :size="12" fill="currentColor"/></strong>
                  <small v-if="uses.length>1 || (room.unit && !room.number.includes('单元'))">{{[room.unit && !room.number.includes('单元') ? room.unit+'单元' : '',uses.length>1 ? room.usage : ''].filter(Boolean).join(' · ')}}</small>
                  <small>公示建筑 {{digits(room.area)}} ㎡</small>
                  <span class="tile-status">{{roomStatusText(room)}}</span>
                </button>
              </div>
            </div>
          </div>
          <footer class="matrix-footer">
            <span v-if="fromDay && !compare.snapshot">对比日期无有效快照</span>
            <span v-else-if="removed.length">对比日期有 {{removed.length}} 条记录未出现在目标快照</span>
            <span v-else-if="rooms.length && activeView==='table'">{{rooms.some(row=>row.floor_basis==='graph') ? '楼层按原站图形销控显示。' : '部分楼层由房号推算。'}}</span>
          </footer>
        </div>
      </div>
    </section>
    <section v-else class="card empty"><Grid2X2 :size="32"/><strong>{{loading?'正在读取楼栋':'暂无有效楼栋快照'}}</strong><RouterLink :to="{name:'crawl'}" class="button">查看数据采集</RouterLink></section>
  </div>
</template>

<style scoped>
.matrix-summary{display:flex;align-items:center;flex-wrap:wrap;gap:6px 14px;margin:3px 0 12px;padding:8px 10px;border-radius:7px;background:var(--light);color:var(--soft);font-size:12px}
.matrix-summary strong{color:var(--text);margin-left:2px}
.matrix-summary .summary-available,.matrix-summary .summary-available strong{color:var(--green)}
.matrix-status-note{margin:-4px 0 10px;color:var(--muted);font-size:11px;line-height:1.5}
.matrix-status-note summary{width:fit-content;cursor:pointer}
.matrix-status-note p{margin-top:4px}
.matrix-summary small{color:var(--muted);font-size:11px}
.floor-label{padding:4px;text-align:center}
.matrix-room-grid{display:flex;gap:8px}
.matrix-room-grid.graph-layout{display:grid;grid-auto-columns:clamp(106px,30vw,120px)}
.matrix-body{display:grid;grid-template-columns:214px minmax(0,1fr);gap:16px;align-items:start}
.matrix-controls{display:grid;gap:10px;min-width:0;padding:12px;border-radius:9px;background:var(--light);border:1px solid var(--line)}
.matrix-controls label{display:grid;gap:4px;min-width:0;color:var(--soft);font-size:11px}
.matrix-controls .control,.matrix-search input{width:100%;max-width:none;min-width:0;background:var(--card)}
.matrix-primary,.matrix-advanced,.matrix-date{display:grid;min-width:0;gap:9px}
.matrix-more{border-top:1px solid var(--line);padding-top:8px}
.matrix-more summary{cursor:pointer;color:var(--text);font-size:12px;font-weight:650}
.matrix-advanced{padding-top:9px}
.matrix-range{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));min-width:0;gap:5px;padding:0;border:0}
.matrix-range legend{font-size:11px;color:var(--soft);margin-bottom:4px}
.matrix-checks{display:flex;flex-wrap:wrap;gap:6px 9px}
.matrix-checks label{display:flex;align-items:center;gap:4px}
.matrix-reset,.matrix-date .link-button{font-size:11px}
.matrix-data{min-width:0}
.matrix-view-bar{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:9px}
.matrix-view-bar .segments button:disabled{opacity:.5;cursor:default}
.matrix-view-extra{margin-left:5px;font-weight:500}
.matrix-count{margin-left:auto;color:var(--muted);font-size:11px;white-space:nowrap}
.matrix-picked{outline:2px solid var(--blue);outline-offset:-2px}
.matrix-legend{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin:1px 0 10px;padding:0;list-style:none}
.matrix-legend li{display:flex;align-items:center;gap:5px;padding:3px 7px;border-radius:5px;background:var(--status-bg,var(--light));color:var(--status,var(--soft));font-size:11px;font-weight:650}
.matrix-legend i{width:7px;height:7px;border-radius:2px;background:var(--status-accent,var(--muted))}
.source-link{margin:0;flex-wrap:wrap;gap:5px 9px;font-size:11px;color:var(--blue)}
.source-link a{display:inline-flex;align-items:center;gap:4px}
@media(max-width:820px){
  .matrix-body{grid-template-columns:minmax(0,1fr);gap:12px}
  .matrix-primary{grid-template-columns:repeat(2,minmax(0,1fr))}
  .matrix-room-search{grid-column:1/-1}
  .matrix-advanced{grid-template-columns:repeat(2,minmax(0,1fr))}
  .matrix-checks{grid-column:1/-1}
}
</style>
