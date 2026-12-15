<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowRight, Building2, Crosshair, ExternalLink, Minus, Plus, Search } from 'lucide-vue-next'
import { planBuildingTarget, roomRouteTarget } from './hanfengNavigation'
import { planAreas, planBuildingCode, planPoints, planReference, type PlanArea } from './hanfengPlan'
import PlanFloor from './PlanFloor.vue'
import { digits, timestamp, useWorkspace, type Row } from './state'

const props = defineProps<{ buildings: Row[]; loading: boolean }>()
const emit = defineEmits<{ matrix: [id: string] }>()
const ws = useWorkspace()
const route = useRoute(), router = useRouter()
const linkedBuilding = computed(() => planBuildingTarget(route.query))
const linkedRoom = computed(() => roomRouteTarget(route.query))
const image = '/demo-plan.svg'
const showBuildingLabels = ref(true)
const showAreas = ref(true)
type AreaProfile = {building_id: string; usage: string; area: number; rooms: number; available: number}
const areaProfiles = ref(new Map<string, AreaProfile[]>())
const areaLoadError = ref(false)
let areaRequest = 0
async function loadAreas() {
  const current = ++areaRequest
  try {
    const rows: AreaProfile[] = await ws.api('/buildings/area-profiles')
    if (current !== areaRequest) return
    const byBuilding = new Map<string, AreaProfile[]>()
    for (const row of rows) {
      const list = byBuilding.get(row.building_id) ?? []
      list.push(row)
      byBuilding.set(row.building_id, list)
    }
    areaProfiles.value = byBuilding
    areaLoadError.value = false
  } catch {
    if (current === areaRequest) areaLoadError.value = true
  }
}
watch(() => ws.revision, loadAreas, {immediate:true})
const stage = ref<HTMLElement>()
const width = ref(0)
const height = ref(0)
const area = ref<PlanArea | 'all'>('all')
const zoom = ref(1)
const center = ref({ x: 600, y: 440 })
const chosen = ref('A1')
const query = ref('')
const availableOnly = ref(false)
const dragging = ref(false)

const byCode = computed(() => {
  const map = new Map<string, Row>()
  const ambiguous = new Set<string>()
  for (const building of props.buildings) {
    const code = planBuildingCode(building.name)
    if (!code || ambiguous.has(code)) continue
    if (map.has(code)) {
      ambiguous.add(code)
      map.delete(code)
    } else map.set(code, building)
  }
  return map
})
const points = computed(() => planPoints.map(point => ({ ...point, data: byCode.value.get(point.code) })))
type Point = typeof points.value[number]
const matched = computed(() => points.value.filter(point => point.data).length)
const areaPoints = computed(() => points.value.filter(point => area.value === 'all' || point.area === area.value))
const markers = computed(() => areaPoints.value.filter(point => !availableOnly.value || Number(point.data?.available) > 0))
const normalizedQuery = computed(() => query.value.normalize('NFKC').toUpperCase().replace(/[\s号楼]/g, ''))
const results = computed(() => markers.value.filter(point => !normalizedQuery.value || point.code.includes(normalizedQuery.value)))
const selected = computed(() => markers.value.find(point => point.code === chosen.value))
const selectedProfiles = computed(() => areaProfiles.value.get(selected.value?.data?.id ?? '') ?? [])
const visiblePins = computed(() => markers.value.filter(point => showBuildingLabels.value || visibleArea(point)))
const totalAvailable = computed(() => areaPoints.value.reduce((total, point) => total + Number(point.data?.available || 0), 0))
const viewportFit = computed(() => Math.max(0.05, Math.min((width.value - 28) / planReference.width, (height.value - 35) / planReference.height)))
const scale = computed(() => viewportFit.value * zoom.value)
const markerScale = computed(() => scale.value < .37 ? 'compact' : 'large')
const origin = computed(() => ({
  x: width.value / 2 - center.value.x * scale.value,
  y: height.value / 2 - center.value.y * scale.value,
}))
const imageStyle = computed(() => ({
  width: planReference.width * scale.value + 'px',
  height: planReference.height * scale.value + 'px',
  left: origin.value.x + 'px',
  top: origin.value.y + 'px',
}))

function visibleArea(point: Point) {
  return showAreas.value && point.distinctSaleAreas.length > 0 && (scale.value >= .70 || chosen.value === point.code)
}
function markerTitle(point: Point) {
  const title = point.code + ' · ' + availability(point)
  if (!visibleArea(point)) return title
  return title + ' · 出售面积 ' + point.distinctSaleAreas.join(' / ') + ' ㎡'
}
function selectAreas(event: Event) {
  showAreas.value = (event.target as HTMLInputElement).checked
  if (showAreas.value && selected.value && scale.value < .70) select(selected.value, true)
}

function availability(point: Point) {
  if (!point.data) return '待匹配'
  if (!point.data.homes) return '无住宅记录'
  return '可售 ' + digits(point.data.available) + ' 套'
}
function markerStatus(point: Point) {
  if (!point.data?.homes) return 'untracked'
  if (!point.data.available) return 'empty-stock'
  return Number(point.data.available) >= 10 ? 'high-stock' : 'low-stock'
}
function position(point: Point) {
  return { left: origin.value.x + point.x * scale.value + 'px', top: origin.value.y + point.y * scale.value + 'px' }
}
function panTo(x: number, y: number) {
  center.value = {
    x: Math.max(0, Math.min(x, planReference.width)),
    y: Math.max(0, Math.min(y, planReference.height)),
  }
}
function changeZoom(factor: number) { zoom.value = Math.max(.7, Math.min(7, zoom.value * factor)) }
function frameArea(value: PlanArea | 'all') {
  area.value = value
  if (value === 'all') {
    center.value = { x: 600, y: 440 }
    zoom.value = 1
    return
  }
  const coordinates = areaPoints.value
  const xs = coordinates.map(point => point.x)
  const ys = coordinates.map(point => point.y)
  const left = Math.min(...xs), right = Math.max(...xs)
  const top = Math.min(...ys), bottom = Math.max(...ys)
  const targetScale = Math.min((width.value - 38) / (right - left + 480), (height.value - 42) / (bottom - top + 230))
  zoom.value = Math.max(1, Math.min(7, targetScale / viewportFit.value))
  panTo((left + right) / 2, (top + bottom) / 2)
  if (!selected.value) chosen.value = markers.value[0]?.code || ''
}
function select(point: Point, locate = false) {
  chosen.value = point.code
  if (!locate) return
  zoom.value = Math.max(zoom.value, Math.min(7, (showAreas.value ? .85 : .62) / viewportFit.value))
  panTo(point.x, point.y)
}
function selectFromMap(point: Point, locate = false) {
  select(point,locate)
  if (linkedBuilding.value && linkedBuilding.value !== point.code) {
    void router.replace({query:{view:'plan',building:point.code}})
  }
}
watch([linkedBuilding, () => width.value > 0, () => linkedRoom.value.room, () => linkedRoom.value.floor], ([code,ready]) => {
  if (!code || !ready) return
  const point = points.value.find(item => item.code === code)
  if (!point) return
  area.value = point.area
  query.value = ''
  availableOnly.value = false
  select(point,true)
}, {immediate:true})
function locateResult() {
  if (!results.value.length) return
  const exact = results.value.find(point => point.code === normalizedQuery.value)
  selectFromMap(exact || results.value[0], true)
}

let observer: ResizeObserver | undefined
type Drag = { id: number; x: number; y: number; center: {x: number; y: number} }
let drag: Drag | undefined
function measure() {
  width.value = stage.value?.clientWidth || 0
  height.value = stage.value?.clientHeight || 0
}
onMounted(() => {
  measure()
  observer = new ResizeObserver(measure)
  if (stage.value) observer.observe(stage.value)
})
onUnmounted(() => observer?.disconnect())

function pointerDown(event: PointerEvent) {
  if (!event.isPrimary || event.button !== 0 || (event.target as HTMLElement).closest('button, a')) return
  stage.value?.setPointerCapture(event.pointerId)
  drag = { id:event.pointerId, x:event.clientX, y:event.clientY, center:{ ...center.value } }
  dragging.value = true
}
function pointerMove(event: PointerEvent) {
  if (!drag || drag.id !== event.pointerId) return
  panTo(drag.center.x - (event.clientX - drag.x) / scale.value, drag.center.y - (event.clientY - drag.y) / scale.value)
}
function pointerEnd(event: PointerEvent) {
  if (drag?.id !== event.pointerId) return
  drag = undefined
  dragging.value = false
}
function mapKeys(event: KeyboardEvent) {
  if (event.target !== stage.value) return
  const step = 45 / scale.value
  const shifts: Record<string, [number, number]> = {
    ArrowUp: [0,-step], ArrowDown: [0,step], ArrowLeft: [-step,0], ArrowRight: [step,0],
  }
  if (event.key in shifts) {
    const [dx, dy] = shifts[event.key]
    panTo(center.value.x + dx, center.value.y + dy)
  } else if (event.key === '+' || event.key === '=') changeZoom(1.25)
  else if (event.key === '-') changeZoom(.8)
  else return
  event.preventDefault()
}
function wheel(event: WheelEvent) {
  if (!event.ctrlKey && !event.metaKey) return
  event.preventDefault()
  changeZoom(event.deltaY < 0 ? 1.12 : .89)
}
</script>

<template>
  <section class="card panel plan-panel" aria-label="楼栋规划图">
    <div class="panel-head plan-head">
      <div><h2>楼栋规划图 · 模拟</h2><p>{{ loading && !matched ? '正在读取备案数据' : '已关联 ' + matched + ' / ' + planPoints.length + ' 栋' }}<template v-if="matched"> · {{area==='all'?'全部地块':area+' 地块'}}可售住宅 {{digits(totalAvailable)}} 套</template></p></div>
      <a class="button small" :href="image" target="_blank" rel="noopener">查看示意图 <ExternalLink :size="14"/></a>
    </div>
    <div class="plan-toolbar">
      <div class="segments" aria-label="选择地块">
        <button :class="{selected:area==='all'}" :aria-pressed="area==='all'" @click="frameArea('all')">全部</button>
        <button v-for="parcel in planAreas" :key="parcel" :class="{selected:area===parcel}" :aria-pressed="area===parcel" @click="frameArea(parcel)">{{parcel}} 区</button>
      </div>
      <label class="plan-check"><input v-model="availableOnly" type="checkbox">仅可售住宅</label>
      <div class="plan-layers" aria-label="地图标注">
        <label class="plan-check"><input v-model="showBuildingLabels" type="checkbox">楼栋标注</label>
        <label class="plan-check"><input :checked="showAreas" type="checkbox" @change="selectAreas">出售面积标注</label>
      </div>
      <form class="plan-search" role="search" @submit.prevent="locateResult">
        <label><Search :size="16"/><input v-model="query" placeholder="楼栋号，如 A1" aria-label="规划图楼栋搜索" maxlength="20"></label>
        <button class="button small" :disabled="!results.length" type="submit">定位</button>
      </form>
    </div>
    <PlanFloor v-if="selected && selected.code===linkedBuilding && (linkedRoom.room || linkedRoom.floor)"
      :code="selected.code" :building="selected.data?.id" :building-loading="loading" v-bind="linkedRoom"/>
    <div class="plan-grid">
      <div>
        <div ref="stage" class="plan-stage" :class="{dragging}" tabindex="0" role="group" aria-label="可拖动楼栋地图"
          @pointerdown="pointerDown" @pointermove="pointerMove" @pointerup="pointerEnd" @pointercancel="pointerEnd"
          @lostpointercapture="pointerEnd" @keydown="mapKeys" @wheel="wheel">
          <img :src="image" :style="imageStyle" alt="" draggable="false" />
          <button v-for="point in visiblePins" :key="point.code" class="plan-pin" :class="[markerStatus(point),markerScale,{active:chosen===point.code,'has-area':visibleArea(point)}]"
            :style="position(point)" :aria-label="point.code+' 号楼，'+availability(point)"
            :aria-pressed="chosen===point.code" :tabindex="chosen===point.code?0:-1" :title="markerTitle(point)" @click="selectFromMap(point)">
            <span v-if="showBuildingLabels" class="pin-identity">{{point.code}}<b v-if="markerScale==='large' && point.data?.homes" aria-hidden="true">{{digits(point.data.available)}}</b></span>
            <span v-if="visibleArea(point)" class="pin-area">{{point.distinctSaleAreas.join(' / ')}} ㎡</span>
          </button>
          <button v-if="selected?.data && (showAreas || showBuildingLabels)" type="button" class="plan-quick button" @click="emit('matrix',selected.data.id)">
            {{selected.code}} · {{availability(selected)}} <ArrowRight :size="14"/>
          </button>
          <div v-if="showAreas && selected" class="plan-area-overlay" aria-label="地图选中楼栋出售面积">
            <strong>{{selected.code}} 出售面积</strong>
            <div v-if="selected.distinctSaleAreas.length" class="plan-sale-values"><span v-for="size in selected.distinctSaleAreas" :key="size">{{size}} ㎡</span></div>
            <p v-else class="plan-time">图中未标出售面积</p>
          </div>
          <div class="plan-controls" aria-label="地图缩放">
            <button class="button" type="button" aria-label="放大规划图" title="放大" @click="changeZoom(1.25)"><Plus :size="17"/></button>
            <button class="button" type="button" aria-label="缩小规划图" title="缩小" @click="changeZoom(.8)"><Minus :size="17"/></button>
            <button class="button" type="button" aria-label="复位规划图" title="复位视野" @click="frameArea(area)"><Crosshair :size="17"/></button>
          </div>
        </div>
        <div class="plan-legend" aria-label="住宅可售图例">
          <span><i class="high-stock"></i>可售 ≥10 套</span><span><i class="low-stock"></i>可售 1–9 套</span>
          <span><i class="empty-stock"></i>可售 0 套</span><span><i class="untracked"></i>无住宅记录或待匹配</span>
        </div>
        <p v-if="showAreas && scale < .70" class="plan-area-hint">放大后显示相邻楼栋的出售面积。</p>
      </div>

      <aside class="plan-side" aria-label="选中楼栋详情">
        <div class="plan-detail" v-if="selected">
          <p class="plan-parcel"><Building2 :size="16"/>{{selected.area}} 区</p>
          <h3>{{selected.code}} 号楼</h3>
          <div class="plan-area-detail plan-sale-detail">
            <h4>规划图出售面积</h4>
            <ul v-if="selected.saleAreas.length" class="plan-sale-values" aria-label="规划图出售面积，从左到右">
              <li v-for="(size,index) in selected.saleAreas" :key="index">{{size}} ㎡</li>
            </ul>
            <p v-else class="plan-time">图中未标出售面积</p>
          </div>
          <template v-if="selected.data">
            <dl>
              <div><dt>可售住宅</dt><dd>{{digits(selected.data.available)}} <small>套</small></dd></div>
              <div><dt>已覆盖住宅</dt><dd>{{digits(selected.data.homes)}} <small>套</small></dd></div>
              <div><dt>已签约或备案</dt><dd>{{digits(selected.data.signed)}} <small>套</small></dd></div>
              <div><dt>公开总楼层</dt><dd>{{digits(selected.data.floors)}} <small v-if="selected.data.floors">层</small></dd></div>
            </dl>
            <div class="plan-area-detail">
              <h4>备案建筑面积</h4>
              <ul v-if="selectedProfiles.length" class="plan-area-values" aria-label="备案建筑面积明细">
                <li v-for="entry in selectedProfiles" :key="entry.usage+entry.area">
                  <span><strong>{{digits(entry.area)}} ㎡</strong><small>{{entry.usage}}</small></span>
                  <small>{{entry.rooms}} 套 · 可售 {{entry.available}}</small>
                </li>
              </ul>
              <p v-else class="plan-time">{{areaLoadError ? '暂时无法读取备案面积' : '暂无公开面积'}}
                <button v-if="areaLoadError" class="link-button" @click="loadAreas">重试</button>
              </p>
            </div>
            <p class="plan-time">最近有效采集 {{timestamp(selected.data.last_verified)}}</p>
            <button class="button primary" @click="emit('matrix',selected.data.id)">查看 {{selected.code}} 销控 <ArrowRight :size="15"/></button>
          </template>
          <p v-else class="muted">{{ loading ? '正在读取该楼栋数据' : '该楼栋待匹配公开备案数据' }}</p>
        </div>
        <div v-else class="plan-detail muted">选择地图上的楼栋查看公开库存。</div>
        <div class="plan-list">
          <h3>{{normalizedQuery?'搜索结果':'当前地块楼栋'}} <span>{{results.length}}</span></h3>
          <div class="plan-results">
            <button v-for="point in results" :key="point.code" :class="{selected:chosen===point.code}" @click="selectFromMap(point,true)">
              <span><i :class="markerStatus(point)"></i>{{point.code}}</span><small>{{availability(point)}}</small>
            </button>
            <p v-if="!results.length" class="muted">当前地块和筛选条件下无匹配楼栋。</p>
          </div>
        </div>
      </aside>
    </div>
    <p class="plan-note">示意图仅供演示。楼栋、户位、出售面积与备案面积均为模拟值，不对应实际楼盘。</p>
  </section>
</template>

<style scoped>
.plan-head{align-items:center}
.plan-toolbar{display:flex;align-items:center;gap:9px 14px;flex-wrap:wrap;margin-bottom:13px}
.plan-check{display:flex;align-items:center;gap:5px;color:var(--soft);font-size:12px;white-space:nowrap}
.plan-layers{display:flex;gap:9px;flex-wrap:wrap;padding-inline-start:9px;border-inline-start:1px solid var(--line)}
.plan-search{display:flex;align-items:center;gap:5px;margin-left:auto}
.plan-search label{position:relative;color:var(--muted)}
.plan-search label svg{position:absolute;left:9px;top:8px}
.plan-search input{width:150px;height:32px;padding:0 7px 0 31px;border:1px solid var(--line);border-radius:7px;color:var(--text);background:var(--light);font-size:12px}
.plan-grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(220px,26%);gap:12px}
.plan-grid>div,.plan-side{min-width:0}
.plan-stage{height:clamp(550px,72vh,820px);position:relative;overflow:hidden;border:1px solid var(--line);border-radius:9px;background:#d9e0d4;cursor:grab;touch-action:none;user-select:none;isolation:isolate}
.plan-stage.dragging{cursor:grabbing}
.plan-stage>img{position:absolute;max-width:none;pointer-events:none;user-select:none}
.plan-pin{position:absolute;transform:translate(-50%,-50%);border:1px solid #fff;border-radius:5px;box-shadow:0 1px 4px #101e3455;font-size:9px;font-weight:800;line-height:16px;padding:0 2px;min-width:21px;color:white;white-space:nowrap}
.plan-pin.large{font-size:11px;line-height:24px;padding:0 5px}
.pin-identity b{border-left:1px solid #ffffff70;padding-left:4px;margin-left:4px;font-size:10px}
.plan-pin.has-area{display:grid;justify-items:center;padding:2px 4px;line-height:15px}
.pin-area{padding:1px 4px;border-radius:3px;background:#fff5f2;color:#9d2924;font-size:10px;font-weight:750;line-height:14px;font-variant-numeric:tabular-nums}
.plan-area-overlay{position:absolute;top:9px;left:9px;z-index:3;max-width:min(58%,370px);max-height:108px;overflow:auto;padding:7px 9px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--text);font-size:11px;box-shadow:0 2px 8px #1220362e}
.plan-area-overlay .plan-sale-values,.plan-area-overlay p{margin-top:4px}
.plan-area-hint{font-size:11px;color:var(--muted);padding-top:6px}
.plan-area-detail{margin:0 0 10px}
.plan-area-detail h4{margin:0 0 5px;color:var(--soft);font-size:12px}
.plan-sale-detail{margin-top:8px}
.plan-sale-values{display:flex;flex-wrap:wrap;gap:4px;margin:0;padding:0;list-style:none}
.plan-sale-values>*{padding:2px 5px;border-radius:4px;background:#fff0ec;color:#9d2924;white-space:nowrap;font-size:11px;font-weight:750;font-variant-numeric:tabular-nums}
.plan-area-values{margin:0;padding:0;list-style:none;max-height:172px;overflow:auto}
.plan-area-values li,.plan-area-values li>span{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 7px}
.plan-area-values li{justify-content:space-between;padding:5px 2px;border-bottom:1px solid var(--line);font-size:12px}
.plan-area-values small{color:var(--muted);font-size:10px}
.plan-pin:hover,.plan-pin:focus-visible,.plan-pin.active{z-index:2;outline:2px solid #133f9e;outline-offset:1px}
.plan-pin.active{background:#174bc3}
.high-stock{background:#09644b}.low-stock{background:#287b47}.empty-stock{background:#46546c}.untracked{background:#705649}
.plan-quick{display:none}
.plan-controls{position:absolute;top:10px;right:10px;display:grid;gap:4px;z-index:4}
.plan-controls .button{width:34px;min-height:34px;padding:0;box-shadow:0 1px 5px #12203630}
.plan-legend{display:flex;gap:6px 12px;flex-wrap:wrap;padding:9px 0 2px;font-size:11px;color:var(--soft)}
.plan-legend span,.plan-results button>span{display:flex;gap:5px;align-items:center}
.plan-legend i,.plan-results i{display:inline-block;width:9px;height:9px;border-radius:3px}
.plan-side{display:grid;gap:10px;align-content:start}
.plan-detail,.plan-list{border:1px solid var(--line);border-radius:9px;padding:12px;background:var(--light)}
.plan-detail h3{font-size:22px;margin:5px 0 0}
.plan-parcel{display:flex;gap:5px;align-items:center;color:var(--blue);font-size:12px;font-weight:650}
.plan-detail dl{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px;margin:10px 0}
.plan-detail dl div{padding:7px;background:var(--card);border:1px solid var(--line);border-radius:6px}
.plan-detail dt,.plan-time{font-size:10px;color:var(--muted);line-height:1.5}
.plan-detail dd{margin:2px 0 0;color:var(--text);font-size:17px;font-weight:720}
.plan-detail dd small{font-size:10px;font-weight:500;color:var(--muted)}
.plan-detail .button{width:100%;margin-top:9px}
.plan-list h3{display:flex;justify-content:space-between;gap:6px;font-size:13px;margin-bottom:6px}
.plan-list h3 span{color:var(--muted)}
.plan-results{max-height:340px;overflow:auto;overscroll-behavior:contain}
.plan-results button{display:flex;gap:5px;justify-content:space-between;align-items:center;width:100%;min-height:33px;padding:4px 7px;border:0;border-radius:5px;background:none;color:var(--text);font-weight:650;text-align:left}
.plan-results button:hover,.plan-results button.selected{background:var(--blue-bg);color:var(--blue)}
.plan-results small{font-size:11px;font-weight:500;color:var(--muted)}
.plan-note{margin-top:9px;color:var(--muted);font-size:11px;line-height:1.6}
@media(max-width:875px){
  .plan-grid{grid-template-columns:minmax(0,1fr)}
  .plan-side{grid-template-columns:repeat(2,minmax(0,1fr))}
  .plan-stage{height:clamp(510px,65vh,700px)}
  .plan-results{max-height:220px}
}
@media(max-width:480px){
  .plan-search{margin-left:0;width:100%}
  .plan-search label{flex:1}
  .plan-search input{width:100%}
  .plan-side{grid-template-columns:minmax(0,1fr)}
  .plan-detail dl{grid-template-columns:repeat(4,minmax(0,1fr));gap:5px}
  .plan-quick{display:inline-flex;position:absolute;bottom:9px;left:9px;z-index:4;min-height:32px}
  .plan-stage{height:clamp(470px,61svh,600px)}
}
</style>
