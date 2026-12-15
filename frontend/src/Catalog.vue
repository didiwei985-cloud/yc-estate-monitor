<script setup lang="ts">
import { ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowDownToLine, ArrowRight, Building2, Search, Star } from 'lucide-vue-next'
import { digits, timestamp, useWorkspace, type Row } from './state'

const ws=useWorkspace(), route=useRoute(), router=useRouter()
const q=ref(String(route.query.q||'')), developer=ref(''), usage=ref(''), sort=ref('source')
const compare=ref<Row[]>([])
const projects=ref<Row[]>([]), total=ref(0), offset=ref(0), loading=ref(true), error=ref('')
let generation=0
async function load() {
  const current=++generation
  loading.value=true;error.value=''
  try {
    const data=await ws.api('/projects',{q:q.value,developer:developer.value,usage:usage.value,sort:sort.value,offset:offset.value,limit:30})
    if (current===generation) {projects.value=data.items;total.value=data.total}
  } catch(err) {if (current===generation) error.value=(err as Error).message}
  finally {if(current===generation) loading.value=false}
}
function search() { offset.value=0; router.replace({query:q.value?{q:q.value}:{}}); void load() }
watch(()=>route.query.q,value=>{q.value=String(value||'');offset.value=0;void load()})
watch(()=>ws.mode,()=>{compare.value=[]})
watch([sort,usage,()=>ws.revision,()=>ws.mode],()=>{offset.value=0;void load()},{immediate:true})
function toggle(item:Row) {
  if (compare.value.some(row=>row.id===item.id)) compare.value=compare.value.filter(row=>row.id!==item.id)
  else if (compare.value.length<6) compare.value=[...compare.value,item]
  else ws.notice='最多对比 6 条备案记录'
}
async function favorite(item: Row) {
  try {
    if (item.watched) {
      const saved=await ws.api('/watchlists')
      const target=saved.items.find((row:Row)=>row.kind==='project'&&row.target_id===item.id)
      if (target) await ws.api('/watchlists/'+target.id,{},'DELETE')
    } else await ws.api('/watchlists',{},'POST',{kind:'project',target_id:item.id})
    await load()
    ws.notice=item.watched?'已取消关注':'已关注备案项目'
  } catch(err) {ws.notice=(err as Error).message}
}
</script>
<template>
  <div class="workspace"><div class="page-header"><div><h1>备案楼栋</h1><p>检索汉风文旅产业园的备案记录和已采集楼栋</p></div>
    <div class="page-actions"><a class="button" :href="ws.endpoint('/export/projects',{format:'csv'})"><ArrowDownToLine :size="16"/> 导出楼盘</a>
    <RouterLink class="button primary" :to="{name:'focus'}"><Building2 :size="16"/> 汉风文旅产业园</RouterLink></div></div>
    <section class="card panel"><div class="panel-head"><div><h2>备案项目目录</h2><p>{{digits(total)}} 条匹配记录 · 目录覆盖以最近成功任务为准</p></div></div>
      <form class="catalog-filter" @submit.prevent="search"><label class="input-icon"><Search :size="17"/><input class="control" placeholder="备案名称或预售许可证" aria-label="搜索备案项目" v-model="q" maxlength="120"></label>
      <input class="control" placeholder="开发商名称" aria-label="按开发商筛选" v-model="developer"><select class="control" aria-label="楼盘排序" v-model="sort"><option value="source">备案顺序</option><option value="name">项目名称</option><option value="available">可售数量</option><option value="rate">网签备案率</option></select>
      <select class="control" v-model="usage" aria-label="已覆盖用途"><option value="">全部用途</option><option>住宅</option><option>商业</option><option>其他</option></select>
      <button class="button primary">查询</button></form>
      <div v-if="error" class="error-bar">{{error}}</div>
      <div v-if="projects.length" class="table-wrap"><table><thead><tr><th>备案名称</th><th>开发商</th><th>楼栋</th><th>可售住宅</th><th>网签备案率</th><th>最近采集</th><th>对比／收藏</th></tr></thead>
        <tbody><tr v-for="item in projects" :key="item.id"><td><RouterLink class="table-name" :to="{name:'project',params:{id:item.id}}"><Building2 :size="16"/>{{item.name}}<ArrowRight :size="13"/></RouterLink></td>
          <td>{{item.developer||'未公开'}}</td><td>{{item.last_verified?item.buildings:'—'}}</td><td>{{item.last_verified?item.available:'—'}}</td>
          <td>{{item.rate==null?'—':digits(item.rate)+'%'}}</td><td>{{timestamp(item.last_verified)}}</td><td><label class="check"><input type="checkbox" :aria-label="'选择对比 '+item.name" :checked="compare.some(row=>row.id===item.id)" @change="toggle(item)">对比</label><button class="icon-button" :aria-label="item.watched?'取消关注':'关注备案项目'" @click="favorite(item)"><Star :size="16" :fill="item.watched?'currentColor':'none'"/></button></td></tr></tbody></table></div>
      <div v-else class="empty"><Search :size="29"/><strong>{{loading?'正在读取目录':'暂无匹配的备案记录'}}</strong></div>
      <div class="pagination" v-if="total>30"><button class="button small" :disabled="offset===0" @click="offset-=30;load()">上一页</button><span>{{offset+1}}–{{Math.min(offset+30,total)}} / {{total}}</span><button class="button small" :disabled="offset+30>=total" @click="offset+=30;load()">下一页</button></div>
    </section>
    <section v-if="compare.length" class="card panel"><div class="panel-head"><div><h2>备案记录对比</h2><p>已选 {{compare.length}} / 6 条</p></div><button class="button small" @click="compare=[]">清空</button></div>
      <div class="table-wrap"><table><thead><tr><th>备案名称</th><th>楼栋</th><th>已覆盖住宅</th><th>可售</th><th>已签约或备案</th><th>网签备案率</th><th>最近有效采集</th></tr></thead><tbody>
        <tr v-for="item in compare" :key="item.id"><td>{{item.name}}</td><td>{{item.last_verified?digits(item.buildings):'—'}}</td><td>{{item.last_verified?digits(item.homes):'—'}}</td>
          <td>{{item.last_verified?digits(item.available):'—'}}</td><td>{{item.last_verified?digits(item.signed):'—'}}</td><td>{{item.rate==null?'—':digits(item.rate)+'%'}}</td><td>{{timestamp(item.last_verified)}}</td></tr>
      </tbody></table></div>
    </section>
  </div>
</template>
