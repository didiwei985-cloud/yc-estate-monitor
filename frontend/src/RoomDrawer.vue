<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ArrowUpRight, CalendarClock, ExternalLink, Layers3, MapPin, Star, X } from 'lucide-vue-next'
import { planLocation } from './hanfengNavigation'
import { digits, price, statuses, timestamp, useWorkspace, type Row } from './state'
import { withRoomPosition } from './roomPosition'

const ws = useWorkspace()
const id = ws.room
const historical = computed(() => Boolean(ws.roomSnapshot))
const info = ref<Row>({})
const plan = computed(() => {
  if (ws.mode !== 'demo' || !info.value.id) return null
  const at = new Date(info.value.last_verified ?? '')
  const day = historical.value && !Number.isNaN(at.getTime())
    ? new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit'}).format(at) : undefined
  return planLocation(info.value.building_name, info.value, undefined, day)
})
const quotes = ref<Row[]>([])
const error = ref('')
const busy = ref(false)
const position = ref('')
const orientation = ref('')
const layout = ref('')
const note = ref('')
const manualPrice = ref<number|string>('')
const discount = ref(100)
const quoteSource = ref('售楼处')
const category = ref('售楼处报价')
const edit = ref<'manual'|'quote'|'note'|''>('')
const close = ref<HTMLButtonElement>()
const mask = ref<HTMLElement>()
const previousFocus = document.activeElement as HTMLElement|null

async function load() {
  try {
    const [room, prices] = await Promise.all([ws.api('/rooms/'+id),ws.api('/rooms/'+id+'/prices')])
    info.value = withRoomPosition(historical.value ? {...room,detail_sale_raw:null,graph_status:null,...ws.roomSnapshot} : room, room.floors)
    quotes.value = prices
    position.value=room.manual_position||''
    orientation.value=room.manual_orientation||''
    layout.value=room.manual_layout||''
  } catch (err) { error.value=(err as Error).message }
}
function dismiss() { ws.room=''; previousFocus?.focus() }
onMounted(() => {void load(); close.value?.focus()})
function trap(event: KeyboardEvent) {
  if (event.key !== 'Tab') return
  const items = Array.from(mask.value?.querySelectorAll<HTMLElement>('button:not([disabled]),input,textarea,select,a[href]') || [])
  if (event.shiftKey && document.activeElement===items[0]) {event.preventDefault(); items.at(-1)?.focus()}
  else if (!event.shiftKey && document.activeElement===items.at(-1)) {event.preventDefault(); items[0]?.focus()}
}
async function perform(fn: () => Promise<unknown>, message: string) {
  busy.value=true;error.value=''
  try {await fn();await load();ws.changed();ws.notice=message;edit.value=''}
  catch (err) {error.value=(err as Error).message}
  finally {busy.value=false}
}
async function favorite() {
  await perform(async () => {
    if (!info.value.watched) await ws.api('/watchlists',{},'POST',{kind:'room',target_id:id})
    else {
      const saved=await ws.api('/watchlists')
      const item=saved.items.find((item:Row)=>item.kind==='room'&&item.target_id===id)
      if (item) await ws.api('/watchlists/'+item.id,{},'DELETE')
    }
  }, info.value.watched?'已取消收藏':'已收藏房源')
}
function saveInfo() {return perform(() => ws.api('/rooms/'+id+'/manual-information',{},'PATCH',
  {position:position.value||null,orientation:orientation.value||null,layout:layout.value||null}),'已保存人工字段')}
function saveQuote() {return perform(() => ws.api('/rooms/'+id+'/prices',{},'POST',
  {unit_price:manualPrice.value,discount:discount.value/100,source:quoteSource.value,category:category.value}),'已添加报价')}
function saveNote() {return perform(() => ws.api('/rooms/'+id+'/notes',{},'POST',{note:note.value}),'已保存备注')}
</script>

<template>
  <div class="overlay drawer-overlay" @click.self="dismiss">
    <section ref="mask" class="drawer" role="dialog" aria-modal="true" aria-label="房源详情" @keydown="trap">
      <div class="drawer-header"><div><small>{{historical?'历史快照':'房源详情'}}</small><h2>{{info.building_name||'正在读取'}} <span v-if="info.number">· {{info.number}}</span></h2></div>
        <button class="icon-button" ref="close" aria-label="关闭房源详情" @click="dismiss"><X :size="22"/></button></div>
      <div class="drawer-body">
        <div class="error-bar" v-if="error">{{error}}</div>
        <template v-if="info.id">
          <div class="drawer-actions">
            <span class="badge status-color" :class="info.status.toLowerCase()">{{info.status_label}}</span>
            <span v-if="info.missing && !historical" class="badge status-color unknown">最近缺失 · 待核实</span>
            <RouterLink v-if="plan" class="button small" :to="plan" @click="ws.room=''"><MapPin :size="15"/> 规划图定位</RouterLink>
            <button v-if="!historical" class="button small" :disabled="busy" @click="favorite"><Star :size="15" :fill="info.watched?'currentColor':'none'"/>{{info.watched?'已收藏':'收藏房源'}}</button>
            <button v-if="!historical" class="button small" @click="ws.toggleCompare(id)"><Layers3 :size="15"/>{{ws.comparison.includes(id)?'移出对比':'加入对比'}}</button>
          </div>
          <dl class="details-grid">
            <template v-if="ws.roomPlanPosition">
              <div><dt>规划图出售面积</dt><dd>{{digits(ws.roomPlanPosition.area)}} ㎡</dd></div>
              <div><dt>{{ws.roomPlanPosition.confirmed ? '已确认户位' : '模拟户位'}}</dt>
                <dd>{{[ws.roomPlanPosition.wing,ws.roomPlanPosition.unit && ws.roomPlanPosition.unit+'单元',ws.roomPlanPosition.side].filter(Boolean).join(' · ')}}</dd></div>
            </template>
            <div><dt>公示建筑面积</dt><dd>{{info.area?digits(info.area)+' ㎡':'未公开'}}</dd></div>
            <div><dt>套内面积</dt><dd>{{info.interior?digits(info.interior)+' ㎡':'未公开'}}</dd></div>
            <div><dt>楼层</dt><dd>{{info.graph_position?.floor_label??info.floor??'未公开'}}<small v-if="info.floor_basis==='number'"> 房号推算</small></dd></div>
            <div><dt>单元</dt><dd>{{info.unit||'未公开'}}</dd></div>
            <div><dt>用途</dt><dd>{{info.usage||'未公开'}}</dd></div>
            <div><dt>公开户型</dt><dd>{{info.layout||'未公开'}}</dd></div>
            <div><dt>抵押</dt><dd>{{statuses[info.mortgage]||'待核实'}}</dd></div>
            <div><dt>交易限制</dt><dd>{{statuses[info.restriction]||'待核实'}}</dd></div>
            <div v-if="!historical"><dt>连续观察可售</dt><dd>{{info.available_days!=null?info.available_days+' 天':'—'}}</dd></div>
            <div><dt>公开单价字段</dt><dd>{{info.public_price?price(info.public_price)+' /㎡':'未公开'}}</dd></div>
          </dl>
          <div v-if="!historical" class="drawer-block">
            <div class="section-row"><h3>人工信息</h3><button class="link-button" @click="edit=edit==='manual'?'':'manual'">编辑</button></div>
            <p class="muted">边户 {{info.manual_position||'待核实'}} · 朝向 {{info.manual_orientation||'待核实'}} · 户型 {{info.manual_layout||'待核实'}}</p>
            <form v-if="edit==='manual'" class="form-stack" @submit.prevent="saveInfo">
              <label>边户<input class="control" v-model="position" placeholder="例如 东边户" maxlength="50"></label>
              <label>朝向<input class="control" v-model="orientation" placeholder="例如 南北通透" maxlength="50"></label>
              <label>户型<input class="control" v-model="layout" maxlength="50"></label>
              <button class="button primary" :disabled="busy">保存人工信息</button>
            </form>
          </div>
          <div v-if="!historical" class="drawer-block">
            <div class="section-row"><h3>报价记录</h3><button class="link-button" @click="edit=edit==='quote'?'':'quote'">添加报价</button></div>
            <p v-if="!quotes.length" class="muted">暂无人工报价</p>
            <div class="timeline-item" v-for="item in quotes" :key="item.id"><strong>{{price(item.unit_price*item.discount)}} /㎡ · {{item.category}}</strong><small>{{item.source}} · {{timestamp(item.at)}}</small></div>
            <form v-if="edit==='quote'" class="form-stack" @submit.prevent="saveQuote">
              <label>单价（元 /㎡）<input class="control" type="number" step="0.01" min="0.01" required v-model="manualPrice"></label>
              <label>折扣（%）<input class="control" type="number" step="0.01" min="0.01" max="100" required v-model="discount"></label>
              <label>分类<select class="control" v-model="category"><option>售楼处报价</option><option>优惠后报价</option><option>用户录入</option><option>未核实</option></select></label>
              <label>来源<input class="control" maxlength="200" required v-model="quoteSource"></label>
              <button class="button primary" :disabled="busy">保存报价</button>
            </form>
          </div>
          <div v-if="!historical" class="drawer-block">
            <div class="section-row"><h3>购房备注</h3><button class="link-button" @click="edit=edit==='note'?'':'note'">添加备注</button></div>
            <p v-if="!info.notes?.length" class="muted">暂无备注</p>
            <div class="timeline-item" v-for="item in info.notes" :key="item.id"><span>{{item.note}}</span><small>{{timestamp(item.at)}}</small></div>
            <form v-if="edit==='note'" class="form-stack" @submit.prevent="saveNote"><label>备注<textarea class="control" v-model="note" maxlength="2000" required></textarea></label><button class="button primary" :disabled="busy">保存备注</button></form>
          </div>
          <div class="drawer-block">
            <div class="section-row"><h3><CalendarClock :size="17"/> 数据溯源</h3><a v-if="ws.mode==='live' && info.url" class="link-button" :href="info.url" target="_blank" rel="noopener">原始详情 <ExternalLink :size="14"/></a></div>
            <p class="muted">原站列表状态 {{info.raw||'未公开'}}<template v-if="info.detail_sale_raw"> · 单套详情 {{info.detail_sale_raw}}</template><template v-if="info.graph_status"> · 图形销控 {{info.graph_status.label}}</template> · 原始颜色 {{info.raw_color||'列表未提供'}}</p>
            <p class="muted">有效观察 {{timestamp(info.last_verified)}} <template v-if="!historical"> · 首次观察 {{timestamp(info.first_seen)}}</template></p>
            <p v-if="info.graph_status" class="muted">图形销控核实 {{timestamp(info.graph_status.at)}} <a :href="info.graph_status.url" target="_blank" rel="noopener">原站项目</a></p>
            <p v-if="info.details_at && !historical" class="muted">详情字段观察 {{timestamp(info.details_at)}}</p>
            <template v-if="!historical"><div class="timeline-item" v-for="event in info.history" :key="event.id"><strong>{{event.previous_label}} → {{event.current_label}}</strong><small>{{timestamp(event.at)}}</small></div>
              <RouterLink class="link-button" :to="{name:'negotiation',query:{room:id}}" @click="dismiss">查看议价参考 <ArrowUpRight :size="14"/></RouterLink></template>
          </div>
        </template>
      </div>
    </section>
  </div>
</template>
