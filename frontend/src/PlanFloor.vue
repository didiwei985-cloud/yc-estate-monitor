<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { ArrowRight, MapPin } from 'lucide-vue-next'
import MatrixElevation from './MatrixElevation.vue'
import { buildHanfengElevation } from './hanfengElevation'
import { roomFloorLabel, withRoomPosition } from './roomPosition'
import { statuses, useWorkspace, type Row } from './state'

const props = defineProps<{code:string; building?:string; buildingLoading:boolean; room?:string; floor?:string; day?:string}>()
const ws = useWorkspace()
const result = ref<Row>({})
const loading = ref(false)
const failed = ref(false)
let request = 0

async function load() {
  const current = ++request
  result.value = {}
  failed.value = false
  if (!props.building) return
  loading.value = true
  try {
    const data = await ws.api('/buildings/'+props.building+'/matrix',{day:props.day})
    if (current === request) result.value = data
  } catch {
    if (current === request) failed.value = true
  } finally {
    if (current === request) loading.value = false
  }
}
watch([() => props.building, () => props.day, () => ws.revision], load, {immediate:true})
onUnmounted(() => { request++ })

const rooms = computed<Row[]>(() => (result.value.items ?? []).map((room:Row) => withRoomPosition(room,result.value.building?.floors)))
const selectedRoom = computed(() => props.room ? rooms.value.find(room => room.id === props.room) : undefined)
const targetFloor = computed(() => selectedRoom.value ? roomFloorLabel(selectedRoom.value) : props.floor)
const floorRooms = computed(() => targetFloor.value ? rooms.value.filter(room => roomFloorLabel(room) === targetFloor.value) :
  selectedRoom.value ? [selectedRoom.value] : [])
const visible = computed(() => new Set<string>(floorRooms.value.map(room => room.id)))
const layout = computed(() => buildHanfengElevation(result.value.building?.name ?? '',rooms.value))
const view = computed(() => floorRooms.value.length && floorRooms.value.every(room => layout.value?.positions.has(room.id)) ? layout.value : null)
const heading = computed(() => [props.code+' 号楼',targetFloor.value,selectedRoom.value?.number].filter(Boolean).join(' · '))
const matrix = computed(() => ({name:'matrix',query:{
  building:props.building,room:selectedRoom.value?.id,floor:targetFloor.value ?? undefined,day:props.day,
}}))

function color(room: Row) {
  return room.restriction && room.restriction !== 'CLEAR' ? room.restriction : room.status
}
function statusText(room: Row) {
  return (room.status === 'UNKNOWN' ? statuses[color(room)] : room.status_label ?? statuses[room.status]) || '待核实'
}
function openRoom(room: Row) {
  ws.openRoom(room.id,props.day ? room : undefined,layout.value?.positions.get(room.id))
}
</script>

<template>
  <section class="plan-floor" aria-label="规划图楼层定位">
    <div class="plan-floor-head">
      <div>
        <p><MapPin :size="14"/> 楼层定位</p>
        <h3>{{heading}}</h3>
        <small v-if="day">{{day}} 快照</small>
      </div>
      <RouterLink v-if="building && floorRooms.length" class="button small" :to="matrix">查看该层销控 <ArrowRight :size="14"/></RouterLink>
    </div>
    <MatrixElevation v-if="view" :layout="view" :visible="visible" :selected-id="selectedRoom?.id ?? ''"
      :status-text="statusText" :status-color="color" @select="openRoom"/>
    <div v-else-if="floorRooms.length" class="plan-floor-rooms">
      <button v-for="room in floorRooms" :key="room.id" type="button" class="button small status-color"
        :class="[color(room).toLowerCase(), {picked:room.id===selectedRoom?.id}]" @click="openRoom(room)">
        {{room.number}} · {{statusText(room)}}
      </button>
    </div>
    <p v-else-if="failed" class="plan-floor-note">暂时无法读取楼层房源 <button class="link-button" type="button" @click="load">重试</button></p>
    <p v-else-if="loading || buildingLoading" class="plan-floor-note">正在读取楼层房源</p>
    <p v-else class="plan-floor-note">{{!building ? '该楼栋暂无关联的销控记录' : day ? '该快照暂无对应的楼层房源' : '暂无对应的楼层房源'}}</p>
    <p v-if="!loading && !failed && floorRooms.length && room && !selectedRoom" class="plan-floor-note">该快照暂无此房号，已显示对应楼层。</p>
  </section>
</template>

<style scoped>
.plan-floor{display:grid;grid-template-columns:minmax(165px,23%) minmax(0,1fr);gap:8px 13px;align-items:start;padding:10px;margin-bottom:12px;border:1px solid var(--line);border-radius:9px;background:var(--light)}
.plan-floor-head{display:grid;gap:8px;justify-items:start;min-width:0}
.plan-floor-head p{display:flex;gap:5px;align-items:center;color:var(--blue);font-size:11px;font-weight:650}
.plan-floor-head h3{margin:3px 0;color:var(--text);font-size:14px;overflow-wrap:anywhere}
.plan-floor-head small,.plan-floor-note{color:var(--muted);font-size:11px}
.plan-floor-rooms{display:flex;gap:5px;flex-wrap:wrap}
.plan-floor-rooms .picked{outline:2px solid var(--blue)}
@media(max-width:680px){.plan-floor{grid-template-columns:minmax(0,1fr)}.plan-floor-head{display:flex;justify-content:space-between;align-items:center}.plan-floor-head .button{flex:none}}
</style>
