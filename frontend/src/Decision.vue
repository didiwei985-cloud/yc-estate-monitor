<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { Activity, ArrowDownToLine, Calculator, ClipboardList, Layers3, Star, X } from 'lucide-vue-next'
import { digits, price, statuses, timestamp, useWorkspace, type Row } from './state'
const props=defineProps<{view:string}>()
const ws=useWorkspace(),route=useRoute()
const titles: Record<string,string[]> = {
  compare:['房源对比','横向比较 2–6 套收藏或待看的房源'],
  prices:['价格记录','查看手动记录的报价、折扣和来源'],
  budget:['购房预算','按输入的房价、首付比例和贷款利率测算'],
  negotiation:['议价参考','依据已采集的库存、状态变化和已录入报价'],
  saved:['我的收藏','查看关注中的房源和备案项目'],
  changes:['网签动态','追踪系统观察到的状态变化']
}
const result=ref<Row>({}), rows=ref<Row[]>([]), isLoading=ref(true), error=ref('')
const search=ref(''), optionRows=ref<Row[]>([]), differences=ref(false)
const focus=ref(true), days=ref(30), offset=ref(0)
const roomId=ref(String(route.query.room||''))
const budget=ref({area:120,price:8000,discount:100,down:30,rate:3,years:30})
const fields: {key:string;label:string;type?:string}[]=[
  {key:'building_name',label:'楼栋'},{key:'unit',label:'单元'},{key:'floor',label:'楼层',type:'number'},
  {key:'floors',label:'总楼层',type:'number'},{key:'area',label:'建筑面积',type:'area'},{key:'interior',label:'套内面积',type:'area'},
  {key:'status_label',label:'销售状态'},{key:'mortgage',label:'抵押',type:'status'},{key:'restriction',label:'交易限制',type:'status'},
  {key:'manual_position',label:'边户（人工）'},{key:'manual_orientation',label:'朝向（人工）'},{key:'layout',label:'公开户型'},
  {key:'effective_price',label:'优惠后单价',type:'price'},{key:'total_quote',label:'优惠后总价',type:'price'},
  {key:'down_payment',label:'首付款（30%）',type:'price'},{key:'payment',label:'月供（30年、年利率3%）',type:'price'},
  {key:'available_days',label:'连续观察可售',type:'number'},{key:'building_rate',label:'楼栋网签备案率',type:'percent'},
  {key:'peer_rate',label:'同面积段网签备案率',type:'percent'},{key:'score',label:'偏好匹配',type:'number'},
  {key:'completeness',label:'信息完整度',type:'percent'},{key:'notes',label:'备注',type:'notes'}
]
const budgetFields: Record<string,string>={area:'建筑面积（㎡）',price:'单价（元 /㎡）',discount:'折扣（%）',down:'首付比例（%）',rate:'年利率（%）',years:'贷款年限'}
const budgetResults: Record<string,string>={total:'优惠后总价',down_payment:'预计首付款',payment:'等额本息月供',original:'原始总价',saving:'优惠金额',
  effective_price:'优惠后单价',principal:'贷款本金',interest:'等额本息总利息',first_payment:'等额本金首月',last_payment:'等额本金末月',principal_interest:'等额本金总利息',per_100:'单价每降 100 元可节省'}
let generation=0
async function load() {
  const run=++generation
  isLoading.value=true;error.value=''
  try {
    let info: Row={}
    if (props.view==='compare') {
      info={items:ws.comparison.length>=2?await ws.api('/rooms/compare',{},'POST',{ids:ws.comparison}):[]}
    } else if(props.view==='prices') info={items:await ws.api('/prices')}
    else if(props.view==='saved') info=await ws.api('/watchlists')
    else if(props.view==='changes') info=await ws.api('/changes',{days:days.value,offset:offset.value,limit:30,focus:focus.value})
    else if(props.view==='negotiation') info=await ws.api('/analytics/negotiation-report',{},'POST',{room_id:roomId.value||null})
    else if(props.view==='budget') {
      const b=budget.value
      info=await ws.api('/analytics/budget',{},'POST',{...b,discount:b.discount/100,down:b.down/100,rate:b.rate/100})
    }
    if (run===generation) {result.value=info;rows.value=info.items||[]}
  } catch(err) { if(run===generation) error.value=(err as Error).message }
  finally { if (run===generation) isLoading.value=false }
}
watch([()=>ws.revision,()=>ws.mode,()=>ws.comparison.slice(),days,focus],load,{immediate:true})
watch(()=>route.query.room,value=>{roomId.value=String(value||'');void load()})
watch(()=>ws.mode,()=>{optionRows.value=[];roomId.value='';void load()})
async function options() {
  if(!search.value.trim()){optionRows.value=[];return}
  try {optionRows.value=(await ws.api('/rooms',{q:search.value,limit:10})).items}
  catch(err){error.value=(err as Error).message}
}
async function remove(id:number) {
  try {await ws.api('/watchlists/'+id,{},'DELETE');await load();ws.notice='已移除关注'}
  catch(err){error.value=(err as Error).message}
}
const comparisonFields=computed(()=>differences.value?fields.filter(field=>new Set(rows.value.map(row=>JSON.stringify(row[field.key]))).size>1):fields)
function format(row:Row,field:typeof fields[number]) {
  const value=row[field.key]
  if(value===null||value===undefined||value==='')return '未公开'
  if(field.type==='price')return price(value)
  if(field.type==='area')return digits(value)+' ㎡'
  if(field.type==='status')return statuses[value]||value
  if(field.type==='percent')return digits(value)+'%'
  if(field.type==='notes')return value.map((note:Row)=>note.note).join('；')||'—'
  return value
}
async function report() {
  try {await ws.download('/export/report',props.view==='compare'?{compare_ids:ws.comparison}:{room_id:roomId.value||null},'购房分析.pdf')}
  catch(err){error.value=(err as Error).message}
}
</script>
<template>
  <div class="workspace">
    <div class="page-header"><div><h1>{{titles[view][0]}}</h1><p>{{titles[view][1]}}</p></div>
      <div class="page-actions" v-if="view==='compare' && ws.comparison.length>=2"><a class="button" :href="ws.endpoint('/export/comparison',{ids:ws.comparison.join(','),format:'xlsx'})"><ArrowDownToLine :size="16"/> 导出 Excel</a><button class="button primary" @click="report">导出 PDF</button></div>
      <div class="page-actions" v-else-if="view==='negotiation'"><button class="button primary" @click="report"><ArrowDownToLine :size="16"/> 导出报告</button></div>
      <div class="page-actions" v-else-if="view==='changes'"><a class="button" :href="ws.endpoint('/export/changes',{focus,format:'xlsx'})"><ArrowDownToLine :size="16"/> 导出变化</a></div>
    </div>
    <div v-if="error" class="error-bar">{{error}} <button class="link-button" @click="load">重试</button></div>
    <template v-if="view==='budget'">
      <section class="card panel"><div class="panel-head"><div><h2>报价与贷款条件</h2><p>当前输入为个人测算假设</p></div><Calculator :size="20" class="muted"/></div>
        <form class="form-grid" @submit.prevent="load"><label v-for="[key,label] of Object.entries(budgetFields)" :key="key">{{label}}<input class="control" type="number" :step="key==='years'?1:.01" required v-model="budget[key as keyof typeof budget]"></label><button class="button primary">计算预算</button></form></section>
      <section class="card panel"><div class="panel-head"><div><h2>测算结果</h2><p>房屋价款及贷款测算</p></div></div>
        <dl class="details-grid budget-result"><div v-for="[key,label] in Object.entries(budgetResults)" :key="key"><dt>{{label}}</dt><dd>{{price(result[key])}}</dd></div></dl></section>
    </template>
    <template v-else-if="view==='compare' || view==='negotiation'">
      <section class="card panel"><div class="panel-head"><div><h2>{{view==='compare'?'选择房源':'选择目标房源'}}</h2><p v-if="view==='compare'">已选择 {{ws.comparison.length}} / 6 套</p></div><Layers3 class="muted" :size="19"/></div>
        <form class="catalog-filter" @submit.prevent="options"><input class="control" placeholder="楼栋名称或房号" aria-label="搜索房源" v-model="search"><button class="button">搜索</button></form>
        <div class="option-list" v-if="optionRows.length"><button v-for="item in optionRows" :key="item.id" class="button small"
          @click="view==='compare'?ws.toggleCompare(item.id):(roomId=item.id,load())">{{item.building_name}} · {{item.number}} <span v-if="ws.comparison.includes(item.id)">✓</span></button></div>
        <div class="option-list" v-if="view==='compare' && ws.comparison.length"><button v-for="id in ws.comparison" :key="id" class="filter-chip active" @click="ws.toggleCompare(id)">{{rows.find(r=>r.id===id)?.number||optionRows.find(r=>r.id===id)?.number||id}} <X :size="13"/></button></div>
        <p v-if="view==='negotiation' && result.room" class="selected-room">{{result.room.building_name}} · {{result.room.number}}</p>
      </section>
      <section v-if="view==='compare'" class="card panel"><div class="panel-head"><div><h2>对比明细</h2></div><label class="check"><input type="checkbox" v-model="differences"> 仅显示差异</label></div>
        <div v-if="rows.length" class="table-wrap"><table class="comparison"><thead><tr><th>指标</th><th v-for="row in rows" :key="row.id"><button class="link-button" @click="ws.openRoom(row.id)">{{row.building_name}} · {{row.number}}</button></th></tr></thead>
          <tbody><tr v-for="field in comparisonFields" :key="field.key"><th>{{field.label}}</th><td v-for="row in rows" :key="row.id">{{format(row,field)}}</td></tr></tbody></table></div>
        <div v-else class="empty">选择至少 2 套房源查看对比。</div></section>
      <section v-else class="card panel"><div class="panel-head"><div><h2>库存与替代选择</h2><p>数据范围为已覆盖的公开住宅</p></div></div>
        <div class="inline-metrics"><span>可售住宅 <strong>{{digits(result.statistics?.available)}}</strong></span><span>近 30 天新观察网签 <strong>{{digits(result.recent_signed)}}</strong></span>
          <span>近 30 天重新可售 <strong>{{digits(result.released)}}</strong></span><span v-if="result.room">连续观察可售 <strong>{{digits(result.available_days)}} 天</strong></span>
          <span v-if="result.room">同楼栋相近面积 <strong>{{digits(result.same_building_available)}}</strong></span></div>
        <div class="option-list" v-if="result.peers?.length"><button class="button small" v-for="room in result.peers" :key="room.id" @click="ws.openRoom(room.id)">{{room.building_name}} · {{room.number}} · {{room.area}} ㎡</button></div>
        <ul class="questions"><li v-for="item in result.questions" :key="item">{{item}}</li></ul>
        <div class="option-list" v-if="result.quotes?.length"><span v-for="item in result.quotes" :key="item.id">{{item.source}} · {{price(item.unit_price*item.discount)}} /㎡ · {{timestamp(item.at)}}</span></div>
      </section>
    </template>
    <section v-else-if="view==='saved'" class="card panel"><div class="panel-head"><div><h2>已关注</h2><p>{{result.rooms?.length||0}} 套房源 · {{result.projects?.length||0}} 条备案记录</p></div><Star :size="19" class="muted"/></div>
      <div class="watch-list" v-if="result.items?.length"><div v-for="item in result.items" :key="item.id">
        <button v-if="item.kind==='room'" class="link-button" @click="ws.openRoom(item.target_id)">{{result.rooms?.find((row:Row)=>row.id===item.target_id)?.building_name}} · {{result.rooms?.find((row:Row)=>row.id===item.target_id)?.number}}</button>
        <RouterLink v-else :to="{name:'project',params:{id:item.target_id}}">{{result.projects?.find((row:Row)=>row.id===item.target_id)?.name}}</RouterLink>
        <button class="button small" @click="remove(item.id)">取消关注</button></div></div>
      <div v-else class="empty"><Star :size="28"/><strong>暂无收藏</strong><RouterLink class="button" :to="{name:'matrix'}">查看电子销控</RouterLink></div>
    </section>
    <section v-else class="card panel"><div class="panel-head"><div><h2>{{view==='prices'?'报价流水':'房源变化记录'}}</h2><p v-if="view==='changes'">时间为本系统发现时间</p></div>
      <div v-if="view==='changes'" class="page-actions"><select class="control" v-model="days" aria-label="动态时间范围"><option :value="7">最近 7 天</option><option :value="30">最近 30 天</option><option :value="90">最近 90 天</option></select></div></div>
      <div v-if="rows.length" class="table-wrap"><table><thead><tr><th>房源</th><th>{{view==='prices'?'报价类型':'原状态'}}</th><th>{{view==='prices'?'优惠后单价':'新状态'}}</th><th>{{view==='prices'?'记录来源':'确认结果'}}</th><th>时间</th></tr></thead><tbody>
        <tr v-for="item in rows" :key="item.id"><td><button class="link-button" @click="ws.openRoom(item.room_id)">{{item.building}} · {{item.number}}</button></td><td>{{item.category||item.previous_label}}</td><td>{{view==='prices'?price(item.unit_price*item.discount):item.current_label}}</td><td>{{view==='prices'?item.source:item.confirmed?'已观察':'待核实'}}</td><td>{{timestamp(item.at)}}</td></tr>
      </tbody></table></div><div v-else class="empty"><component :is="view==='prices'?ClipboardList:Activity" :size="27"/><strong>{{isLoading?'正在读取记录':'暂无记录'}}</strong></div>
      <div class="pagination" v-if="view==='changes' && result.total>30"><button class="button small" :disabled="offset===0" @click="offset-=30;load()">上一页</button><span>{{offset+1}}–{{Math.min(offset+30,result.total)}} / {{result.total}}</span><button class="button small" :disabled="offset+30>=result.total" @click="offset+=30;load()">下一页</button></div>
    </section>
  </div>
</template>
