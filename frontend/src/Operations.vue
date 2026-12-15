<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { Bell, CircleCheck, Database, ExternalLink, Pause, Play, RefreshCw, Save, Square } from 'lucide-vue-next'
import { jobStatus, source, timestamp, useWorkspace, type Row } from './state'
const props=defineProps<{view:string}>()
const ws=useWorkspace()
const rows=ref<Row[]>([]), errors=ref(''), config=ref<Row>({}), latest=ref<Row>({})
const chosen=ref(''), progress=ref<Row[]>([]), running=ref(false), busy=ref(false)
const kind=ref('focus'), target=ref('')
const activeStates=['queued','running','paused','canceling']
let eventSource:EventSource|undefined
const active=computed(()=>rows.value.find(row=>row.id===chosen.value))
const activeJob=computed(()=>rows.value.find(row=>activeStates.includes(row.state)))
const notificationOptions = {room:'关注房源变化',new_room:'新公开候选',permit:'关注项目预售证',failure:'采集异常',daily:'每日摘要'}
const headings:Record<string,string[]>={crawl:['数据采集','查看公开来源、采集覆盖、任务与实时日志'],
  settings:['系统设置','管理采集周期、主题、推送和数据备份'],notifications:['消息通知','关注房源更新和采集异常']}

async function load() {
  errors.value=''
  try {
    if (props.view==='crawl') {
      const [jobs,info]=await Promise.all([ws.api('/crawl/jobs'),ws.api('/source/health')])
      rows.value=jobs.items;latest.value=info
      if (!rows.value.some(row=>row.id===chosen.value)) chosen.value=rows.value[0]?.id||''
    } else if (props.view==='settings') config.value=await ws.api('/system/settings')
    else rows.value=(await ws.api('/notifications')).items
  } catch(err) {errors.value=(err as Error).message}
}
function stopStream(){eventSource?.close();eventSource=undefined;running.value=false}
let logGeneration=0
async function follow() {
  stopStream();progress.value=[]
  const generation=++logGeneration, id=chosen.value
  if (!id || props.view!=='crawl') return
  try {
    if (!activeStates.includes(active.value?.state)) {
      const logs=await ws.api('/crawl/jobs/'+id+'/logs')
      if(generation===logGeneration)progress.value=logs
      return
    }
    eventSource=new EventSource(ws.endpoint('/crawl/jobs/'+id+'/stream'))
    running.value=true
    eventSource.onmessage=event=>{if(generation===logGeneration)progress.value=[...progress.value,JSON.parse(event.data)].slice(-500)}
    eventSource.addEventListener('finished',()=>{stopStream();ws.changed();void load()})
    eventSource.onerror=()=>{running.value=false}
  } catch(err){errors.value=(err as Error).message}
}
watch([()=>ws.mode,()=>ws.revision],()=>{void load()},{immediate:true})
watch([chosen,()=>ws.mode],follow)
onUnmounted(stopStream)
async function request(path:string,message:string,method='POST',payload?:unknown) {
  busy.value=true;errors.value=''
  try {
    const result=await ws.api(path,{},method,payload)
    ws.notice=message
    if (path==='/crawl/jobs') chosen.value=result.id
    await load()
    if (path==='/crawl/jobs') void follow()
    return result
  } catch(err){errors.value=(err as Error).message}
  finally{busy.value=false}
}
function control(id:string,action:string){return request('/crawl/jobs/'+id+'/'+action,'任务状态已更新')}
async function backup() {
  const result=await request('/system/backup','已创建备份')
  if (result) ws.notice='已创建 '+result.name
}
function save() {
  const {preferences,...data}=config.value
  return request('/system/settings','设置已保存','PATCH',data)
}
</script>
<template>
  <div class="workspace"><div class="page-header"><div><h1>{{headings[view][0]}}</h1><p>{{headings[view][1]}}</p></div>
    <div class="page-actions"><button v-if="view==='crawl'" class="button" @click="load()"><RefreshCw :size="16"/> 刷新任务</button>
      <button v-if="view==='notifications'" class="button" @click="request('/notifications/test','已生成应用内测试消息')"><Bell :size="15"/> 测试消息</button></div></div>
    <div v-if="errors" class="error-bar">{{errors}}</div>
    <template v-if="view==='crawl'">
      <section class="card panel"><div class="panel-head"><div><h2>数据源</h2><p>永城市商品房信息公开查询</p></div><a v-if="ws.mode==='live'" class="link-button" :href="source" target="_blank" rel="noopener">打开站点 <ExternalLink :size="15"/></a></div>
        <dl class="details-grid operations-grid">
          <div><dt>连接状态</dt><dd>{{latest.source_state==='online'?'已接入':latest.source_state==='error'?'出现异常':ws.mode==='demo'?'演示':'等待采集'}}</dd></div>
          <div><dt>最近有效采集</dt><dd>{{timestamp(latest.updated)}}</dd></div><div><dt>下次汉风采集</dt><dd>{{timestamp(latest.next_focus)}}</dd></div>
          <div><dt>最近成功任务</dt><dd>{{timestamp(latest.last_success?.finished)}}</dd></div>
          <div><dt>最近失败任务</dt><dd>{{timestamp(latest.last_error?.finished)}}</dd></div><div><dt>最近响应耗时</dt><dd>{{latest.job?.response_ms?latest.job.response_ms+' ms':'—'}}</dd></div>
        </dl>
      </section>
      <section class="card panel"><div class="panel-head"><div><h2>采集任务</h2><p>公开来源允许单任务顺序采集</p></div><Database :size="20" class="muted"/></div>
        <form v-if="ws.mode==='live'" class="catalog-filter" @submit.prevent="request('/crawl/jobs','已启动采集','POST',{kind,target})">
          <select class="control" v-model="kind" aria-label="采集类型"><option value="focus">立即采集汉风</option><option value="project">采集指定备案项目</option><option value="building">采集指定楼栋</option><option value="room">更新指定房源</option></select>
          <input class="control" v-if="['project','building','room'].includes(kind)" required v-model="target" placeholder="输入 ID 或备案名称" aria-label="采集目标">
          <button class="button primary" :disabled="busy||Boolean(activeJob)"><Play :size="15"/> 启动采集</button>
          <span v-if="activeJob" class="muted">任务运行中 · {{activeJob.successful}} / {{activeJob.expected??'—'}} 条</span>
        </form>
        <div class="table-wrap" v-if="rows.length"><table><thead><tr><th>任务</th><th>状态</th><th>备案记录</th><th>楼栋 / 房源</th><th>开始</th><th>操作</th></tr></thead>
          <tbody><tr v-for="item in rows" :key="item.id"><td><button class="link-button" @click="chosen=item.id">{{({focus:'汉风采集',project:'指定项目',building:'指定楼栋',room:'指定房源'} as Record<string,string>)[item.kind]||item.kind}}</button></td>
            <td>{{jobStatus[item.state]||item.state}}</td><td>{{item.successful}} / {{item.expected??'—'}}</td><td>{{item.building_count}} / {{item.room_count}}</td><td>{{timestamp(item.started)}}</td>
            <td><div class="inline-actions"><button class="button small" @click="chosen=item.id">日志</button>
              <template v-if="item.id!=='first-live-observation'"><button v-if="['running','paused'].includes(item.state)" class="icon-button" :aria-label="item.state==='paused'?'恢复任务':'暂停任务'" @click="control(item.id,item.state==='paused'?'resume':'pause')"><component :is="item.state==='paused'?Play:Pause" :size="15"/></button>
                <button v-if="['queued','running','paused'].includes(item.state)" class="icon-button" aria-label="取消任务" @click="control(item.id,'cancel')"><Square :size="15"/></button></template></div></td></tr></tbody></table></div>
        <div v-else class="empty">暂无采集记录</div>
      </section>
      <section class="card panel" v-if="chosen"><div class="panel-head"><div><h2>采集日志</h2><p>{{running?'实时更新':jobStatus[active?.state]||'历史任务'}} · {{chosen.slice(0,16)}}</p></div></div>
        <div class="log-view" aria-label="采集日志"><div v-for="item in progress" :key="item.id"><time>{{timestamp(item.at)}}</time><strong :class="item.level.toLowerCase()">{{item.level}}</strong><span>{{item.message}}</span></div><span v-if="!progress.length">暂无日志</span></div>
      </section>
    </template>
    <template v-else-if="view==='settings'">
      <section class="card panel"><div class="panel-head"><div><h2>显示与数据模式</h2></div></div>
        <div class="form-grid"><label>界面主题<select class="control" :value="ws.theme" @change="ws.setTheme(($event.target as HTMLSelectElement).value)"><option value="system">跟随系统</option><option value="light">浅色</option><option value="dark">深色</option></select></label>
          <label>数据模式<select class="control" :value="ws.mode" @change="ws.setMode(($event.target as HTMLSelectElement).value)"><option v-if="ws.status.allow_live" value="live">真实模式</option><option value="demo">演示模式</option></select></label></div></section>
      <section v-if="ws.mode==='live' && Object.keys(config).length" class="card panel"><div class="panel-head"><div><h2>定时采集与推送</h2><p>任务使用北京时间。推送端点由本机环境配置。</p></div></div>
        <form class="form-grid" @submit.prevent="save"><label class="check"><input type="checkbox" v-model="config.schedule_enabled"> 启用定时采集</label><label>汉风采集间隔（小时）<input class="control" type="number" min="6" max="168" required v-model="config.focus_hours"></label>

          <label class="check"><input type="checkbox" v-model="config.push_enabled"> 启用 Bark / Webhook</label><label>静默开始（小时）<input class="control" type="number" min="0" max="23" v-model="config.quiet_start"></label>
          <label>静默结束（小时）<input class="control" type="number" min="0" max="23" v-model="config.quiet_end"></label>
          <fieldset class="event-options"><legend>通知订阅</legend><label v-for="[key,label] in Object.entries(notificationOptions)" :key="key" class="check"><input type="checkbox" :value="key" v-model="config.notification_events">{{label}}</label></fieldset><button class="button primary" :disabled="busy"><Save :size="16"/> 保存设置</button></form></section>
      <section class="card panel"><div class="panel-head"><div><h2>数据库备份</h2><p>本地备份保留近 30 天。真实与演示数据库分别维护。</p></div><button class="button" :disabled="busy" @click="backup"><Database :size="16"/> 立即备份</button></div></section>
    </template>
    <section v-else class="card panel"><div class="panel-head"><div><h2>消息中心</h2><p>{{rows.filter(row=>!row.read).length}} 条未读</p></div></div>
      <div v-if="rows.length" class="notification-list"><div v-for="item in rows" :key="item.id"><Bell :size="19"/><div><strong>{{item.title}}</strong><p>{{item.message}}</p><small>{{timestamp(item.at)}}</small></div>
        <button class="button small" :disabled="busy" @click="request('/notifications/'+item.id,item.read?'已标记未读':'已标记已读','PATCH',{read:!item.read})">{{item.read?'标为未读':'标为已读'}}</button></div></div>
      <div v-else class="empty"><CircleCheck :size="29"/><strong>暂无消息</strong><p>关注房源后，可在这里查看状态变更。</p></div></section>
  </div>
</template>
