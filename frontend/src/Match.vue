<script setup lang="ts">
import { computed, onUnmounted, ref, toRefs, watch } from 'vue'
import { ArrowDownToLine, ArrowUpRight, House, Layers3, MapPin, SlidersHorizontal } from 'lucide-vue-next'
import { buildHanfengElevation, type HanfengHomePosition } from './hanfengElevation'
import { planLocation } from './hanfengNavigation'
import { planAreas, planBuildingCode, planPoints, type PlanArea } from './hanfengPlan'
import { digits, statuses, useWorkspace, type Row } from './state'

type District = 'all' | PlanArea
type Home = {
  room: Row
  code: string | null
  area: number | null
  position?: HanfengHomePosition
  saleStatus: string
  plan: ReturnType<typeof planLocation>
}

const ws = useWorkspace()
const rooms = ref<Row[]>([])
const loading = ref(true)
const error = ref('')
const exporting = ref(false)
const {district,selectedAreas,building,floor,totalFloors,side,buildingSide,status,savedOnly,page} = toRefs(ws.matchFilters)
const pageSize = 24
const results = ref<HTMLElement>()
let request = 0

async function load() {
  const current = ++request
  loading.value = true
  error.value = ''
  try {
    const result = await ws.api('/analytics/selection-inventory')
    if (current === request) rooms.value = result.items
  } catch (err) {
    if (current === request) {
      error.value = (err as Error).message
      rooms.value = []
    }
  } finally {
    if (current === request) loading.value = false
  }
}
watch(() => ws.mode, () => { rooms.value = [] })
watch([() => ws.mode, () => ws.revision], load, {immediate:true})
onUnmounted(() => { request++ })

const nameOrder = new Intl.Collator('zh-CN', {numeric:true})
const homes = computed<Home[]>(() => {
  const byBuilding = new Map<string, Row[]>()
  for (const room of rooms.value) {
    const entries = byBuilding.get(room.building_id) ?? []
    entries.push(room)
    byBuilding.set(room.building_id, entries)
  }
  return [...byBuilding.values()].flatMap(entries => {
    const name = entries[0].building_name
    const code = planBuildingCode(name)
    const positions = ws.mode === 'demo' ? buildHanfengElevation(name, entries)?.positions : undefined
    return entries.map(room => {
      const position = positions?.get(room.id)
      const area = ws.mode === 'demo' ? position?.area ?? null : room.area ?? null
      const saleStatus = room.status === 'UNKNOWN' && room.restriction && room.restriction !== 'CLEAR'
        ? room.restriction : room.status
      const plan = ws.mode === 'demo' ? planLocation(name, room) : null
      return {room, code, position, area, saleStatus, plan}
    })
  }).sort((a,b) => nameOrder.compare(a.code ?? a.room.building_name, b.code ?? b.room.building_name) ||
    (b.room.floor ?? 0) - (a.room.floor ?? 0) || nameOrder.compare(a.room.number,b.room.number))
})

const districts: District[] = ['all', ...planAreas]
const areas = computed(() => {
  const values: number[] = ws.mode === 'demo'
    ? planPoints.filter(point => district.value === 'all' || point.area === district.value).flatMap(point => point.saleAreas)
    : homes.value.flatMap(home => home.area === null ? [] : [home.area])
  return [...new Set(values)].sort((a,b) => a-b)
})
function setDistrict(value: District) {
  if (value === district.value) return
  district.value = value
  selectedAreas.value = selectedAreas.value.filter(area => areas.value.includes(area))
  building.value = ''
}
function toggleArea(value: number) {
  selectedAreas.value = selectedAreas.value.includes(value)
    ? selectedAreas.value.filter(area => area !== value) : [...selectedAreas.value, value]
}

const areaRooms = computed(() => homes.value.filter(home =>
  (district.value === 'all' || home.code?.startsWith(district.value)) &&
  (!selectedAreas.value.length || (home.area !== null && selectedAreas.value.includes(home.area)))))
const buildingOptions = computed(() => [...new Map(areaRooms.value.map(({room}) =>
  [room.building_id, room.building_name])).entries()])
const buildingRooms = computed(() => areaRooms.value.filter(({room}) => !building.value || room.building_id === building.value))
const floorCountOptions = computed(() => [...new Set<number>(buildingRooms.value.map(({room}) => room.floors)
  .filter(value => Number.isInteger(value) && value > 0))].sort((a,b) => a-b))
const floorRooms = computed(() => buildingRooms.value.filter(({room}) => totalFloors.value === null || room.floors === totalFloors.value))
const floorOptions = computed(() => [...new Set<number>(floorRooms.value.map(({room}) => room.floor)
  .filter(value => Number.isInteger(value) && value > 0))].sort((a,b) => b-a))
const statusOptions = computed(() => [...new Set(['AVAILABLE','SUBSCRIBED','SIGNED','FILED','SOLD',
  ...homes.value.map(home => home.saleStatus)])])

watch(buildingOptions, values => {
  if (building.value && !values.some(([id]) => id === building.value)) building.value = ''
})
watch(floorCountOptions, values => {
  if (totalFloors.value !== null && !values.includes(totalFloors.value)) totalFloors.value = null
})
watch(floorOptions, values => {
  if (floor.value !== null && !values.includes(floor.value)) floor.value = null
})

const otherMatches = computed(() => floorRooms.value.filter(home =>
  (floor.value === null || home.room.floor === floor.value) && (!side.value || home.position?.side === side.value) &&
  (!buildingSide.value || home.position?.buildingSide === buildingSide.value) && (!savedOnly.value || home.room.watched)))
const matches = computed(() => otherMatches.value.filter(home => !status.value || home.saleStatus === status.value))
const pageCount = computed(() => Math.max(1, Math.ceil(matches.value.length / pageSize)))
const visible = computed(() => matches.value.slice((page.value-1)*pageSize, page.value*pageSize))
watch([district,selectedAreas,building,floor,totalFloors,side,buildingSide,status,savedOnly], () => { page.value = 1 })
watch(pageCount, value => { page.value = Math.min(page.value,value) })

async function exportMatches() {
  if (loading.value || exporting.value || !matches.value.length) return
  exporting.value = true
  const items = matches.value.map(({room,code,position,area,saleStatus}) => ({
    district:code ? code[0]+'区' : null, building:room.building_name, number:room.number,
    unit:position?.unit ?? room.unit, floor:room.floor, floors:room.floors,
    sale_area:area, public_area:room.area, wing:position?.wing, side:position?.side,
    building_side:position?.buildingSide, position_basis:position ? (position.confirmed ? '已确认' : '模拟户位') : null,
    status:statuses[saleStatus] ?? saleStatus, restriction:room.restriction ? statuses[room.restriction] ?? room.restriction : null,
    mortgage:room.mortgage ? statuses[room.mortgage] ?? room.mortgage : null, missing:Boolean(room.missing)
  }))
  try {
    await ws.download('/export/selection',{items},ws.mode==='demo' ? '智能选房-演示结果.xlsx' : '智能选房-筛选结果.xlsx')
  } catch (err) {
    ws.notice=(err as Error).message
  } finally {
    exporting.value=false
  }
}

function goToPage(value: number) {
  page.value = value
  results.value?.scrollIntoView({block:'start'})
}
function reset() {
  ws.resetMatchFilters()
}
</script>

<template>
  <div class="workspace">
    <div class="page-header">
      <div><h1>智能选房</h1><p>{{ws.mode==='demo' ? '按演示房源筛选住宅' : '按公示建筑面积与销售状态筛选住宅'}}</p></div>
      <RouterLink v-if="ws.mode==='demo'" class="button" to="/hanfeng?view=plan">查看规划图 <ArrowUpRight :size="15"/></RouterLink>
    </div>
    <div v-if="error" class="error-bar" role="alert">{{error}} <button class="link-button" type="button" @click="load">重试</button></div>

    <section class="card panel match-filters" aria-label="购房筛选">
      <div class="match-filter-head">
        <h2><SlidersHorizontal :size="17"/> 购房选项</h2>
        <button type="button" class="link-button" @click="reset">重置筛选</button>
      </div>
      <div v-if="ws.mode==='demo'" class="match-group">
        <div class="match-label">小区分区</div>
        <div class="segments match-districts" role="group" aria-label="小区分区">
          <button v-for="item in districts" :key="item" type="button" :class="{selected:district===item}" :aria-pressed="district===item" @click="setDistrict(item)">
            {{item==='all' ? '全区' : item+' 区'}}
          </button>
        </div>
      </div>
      <div class="match-group">
        <div class="match-label">{{ws.mode==='demo' ? '模拟出售面积' : '建筑面积'}}</div>
        <div class="match-area-list" role="group" aria-label="按面积筛选">
          <button type="button" class="match-area" :aria-pressed="!selectedAreas.length" @click="selectedAreas=[]">全部面积</button>
          <button v-for="area in areas" :key="area" type="button" class="match-area" :aria-pressed="selectedAreas.includes(area)" @click="toggleArea(area)">
            {{digits(area)}} ㎡
          </button>
        </div>
      </div>
      <div class="match-selects">
        <label>楼层
          <select class="control" v-model="floor" aria-label="楼层">
            <option :value="null">全部楼层</option><option v-for="value in floorOptions" :key="value" :value="value">{{value}} 层</option>
          </select>
        </label>
        <label v-if="ws.mode==='demo'">单元户位
          <select class="control" v-model="side" aria-label="单元户位">
            <option value="">全部户位</option><option v-for="value in ['东户','西户','单户']" :key="value">{{value}}</option>
          </select>
        </label>
        <label>销售状态
          <select class="control" v-model="status" aria-label="销售状态">
            <option value="">全部状态</option><option v-for="value in statusOptions" :key="value" :value="value">{{statuses[value] ?? value}}</option>
          </select>
        </label>
        <label>楼栋
          <select class="control" v-model="building" aria-label="楼栋">
            <option value="">全部楼栋</option><option v-for="[id,name] in buildingOptions" :key="id" :value="id">{{planBuildingCode(name) ? planBuildingCode(name)+' 号楼' : name}}</option>
          </select>
        </label>
      </div>
      <details class="match-more">
        <summary>更多筛选</summary>
        <div class="match-selects">
          <label>楼栋总层数
            <select class="control" v-model="totalFloors" aria-label="楼栋总层数">
              <option :value="null">不限总层数</option><option v-for="value in floorCountOptions" :key="value" :value="value">共 {{value}} 层</option>
            </select>
          </label>
          <label v-if="ws.mode==='demo'">整栋位置
            <select class="control" v-model="buildingSide" aria-label="整栋位置">
              <option value="">不限整栋位置</option><option v-for="value in ['东边户','西边户','中间户','单户']" :key="value">{{value}}</option>
            </select>
          </label>
          <label class="match-check"><input type="checkbox" v-model="savedOnly"> 仅收藏</label>
        </div>
      </details>
    </section>

    <section ref="results" class="card panel match-results" :aria-busy="loading">
      <div class="panel-head">
        <div>
          <h2>{{status==='AVAILABLE' ? '可售候选' : '筛选结果'}}</h2>
          <p v-if="!loading && !error" aria-live="polite">{{digits(matches.length)}} 套</p>
        </div>
        <div class="page-actions">
          <RouterLink v-if="ws.comparison.length>=2" class="button small" to="/compare"><Layers3 :size="14"/> 对比 {{ws.comparison.length}} 套</RouterLink>
          <button class="button small" type="button" :disabled="loading || exporting || !matches.length" @click="exportMatches">
            <ArrowDownToLine :size="14"/>{{exporting ? '正在导出' : '导出筛选结果'}}
          </button>
        </div>
      </div>
      <div v-if="visible.length" class="match-homes">
        <article v-for="home in visible" :key="home.room.id" class="match-home">
          <div class="match-home-head">
            <button class="link-button match-room" type="button" @click="ws.openRoom(home.room.id,undefined,home.position)">
              {{home.code ? home.code+' 号楼' : home.room.building_name}} · {{home.room.number}}
            </button>
            <span class="badge status-color" :class="home.saleStatus.toLowerCase()">{{statuses[home.saleStatus] ?? home.room.status_label}}</span>
          </div>
          <div class="match-home-area">
            <strong>{{home.area===null ? '待核实' : digits(home.area)+' ㎡'}}</strong>
            <span>{{ws.mode==='demo' ? '模拟出售面积' : '建筑面积'}}</span>
          </div>
          <div class="match-home-meta">
            <span v-if="home.room.floor!=null">{{home.room.floor}} 层<template v-if="home.room.floors"> / 共 {{home.room.floors}} 层</template></span>
            <span v-if="home.position">{{[home.position.wing,home.position.side,home.position.buildingSide===home.position.side ? '' : home.position.buildingSide].filter(Boolean).join(' · ')}}</span>
            <span v-if="home.room.missing">最近缺失 · 待核实</span>
            <span v-if="home.room.mortgage==='MORTGAGED'">抵押</span>
            <span v-if="home.room.restriction && !['CLEAR',home.saleStatus].includes(home.room.restriction)">{{statuses[home.room.restriction] ?? home.room.restriction}}</span>
          </div>
          <div class="match-home-foot">
            <small v-if="home.position">{{home.position.confirmed ? '户位已确认' : '模拟户位'}}</small>
            <RouterLink v-if="home.plan" class="link-button match-plan-link" :to="home.plan"><MapPin :size="13"/> 规划图定位</RouterLink>
            <button class="button small" type="button" :aria-pressed="ws.comparison.includes(home.room.id)" @click="ws.toggleCompare(home.room.id)">
              {{ws.comparison.includes(home.room.id) ? '已加入对比' : '加入对比'}}
            </button>
          </div>
        </article>
      </div>
      <div v-else class="empty">
        <House :size="26"/>
        <strong>{{loading ? '正在读取房源' : error ? '房源读取失败' : '当前条件下暂无房源'}}</strong>
        <button v-if="!loading && !error && status && otherMatches.length" class="button small" type="button" @click="status=''">查看该条件下的全部状态</button>
      </div>
      <div v-if="pageCount>1" class="pagination" aria-label="结果分页">
        <button class="button small" type="button" :disabled="page===1" @click="goToPage(page-1)">上一页</button>
        <span>第 {{page}} / {{pageCount}} 页</span>
        <button class="button small" type="button" :disabled="page>=pageCount" @click="goToPage(page+1)">下一页</button>
      </div>
    </section>
  </div>
</template>

<style scoped>
.match-filters{display:grid;gap:12px}
.match-filter-head,.match-home-head,.match-home-foot{display:flex;align-items:center;justify-content:space-between;gap:8px}
.match-filter-head h2{display:flex;align-items:center;gap:6px;font-size:15px}
.match-filter-head h2 svg{color:var(--blue)}
.match-filter-head .link-button{font-size:12px}
.match-group{display:grid;gap:6px;justify-items:start;min-width:0}
.match-label,.match-selects label{color:var(--soft);font-size:12px;font-weight:600}
.match-districts{max-width:100%;flex-wrap:wrap}
.match-districts button{padding:6px 10px}
.match-area-list{display:flex;flex-wrap:wrap;gap:6px}
.match-area{padding:4px 9px;min-height:32px;border:1px solid var(--line);border-radius:6px;background:var(--card);color:var(--soft);font-size:12px;white-space:nowrap;font-variant-numeric:tabular-nums}
.match-area:hover,.match-area[aria-pressed=true]{color:var(--blue);border-color:color-mix(in srgb,var(--blue) 40%,var(--line));background:var(--blue-bg)}
.match-area[aria-pressed=true]{font-weight:700}
.match-selects{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:9px}
.match-selects label{display:grid;gap:4px;min-width:0}
.match-selects .control{width:100%;min-width:0}
.match-more{border-top:1px solid var(--line);padding-top:8px}
.match-more summary{cursor:pointer;width:fit-content;font-size:12px;font-weight:640;color:var(--soft)}
.match-more .match-selects{margin-top:9px}
.match-selects .match-check{display:flex;align-items:center;gap:5px;align-self:end;min-height:36px}
.match-results{scroll-margin-top:72px}
.match-homes{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}
.match-home{min-width:0;border:1px solid var(--line);background:var(--light);border-radius:8px;padding:11px;display:grid;gap:6px}
.match-home-head{align-items:flex-start}
.match-home-head .badge{white-space:nowrap;flex:none}
.match-room{font-size:12px;overflow-wrap:anywhere}
.match-home-area{display:flex;align-items:baseline;gap:6px}
.match-home-area strong{color:var(--text);font-size:18px;font-variant-numeric:tabular-nums}
.match-home-area span,.match-home-foot small,.match-home-meta{font-size:11px;color:var(--muted)}
.match-home-meta{display:flex;gap:3px 8px;flex-wrap:wrap}
.match-home-foot .button{margin-left:auto}
.match-home-foot{flex-wrap:wrap}
.match-plan-link{font-size:11px;white-space:nowrap}
@media(max-width:1160px){.match-homes{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:600px){
  .match-selects{grid-template-columns:repeat(2,minmax(0,1fr))}
  .match-homes{grid-template-columns:minmax(0,1fr)}
}
</style>
