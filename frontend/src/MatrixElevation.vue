<script setup lang="ts">
import { computed } from 'vue'
import { ArrowUp } from 'lucide-vue-next'
import type { HanfengElevation } from './hanfengElevation'
import type { Row } from './state'

const props = defineProps<{
  layout: HanfengElevation
  visible: Set<string>
  selectedId: string
  statusText: (room: Row) => string
  statusColor: (room: Row) => string
}>()
defineEmits<{ select: [room: Row] }>()

const floors = computed(() => props.layout.floors.filter(floor => floor.homes.some(room => room && props.visible.has(room.id))))
</script>

<template>
  <aside class="elevation" aria-label="楼层选房图">
      <div class="elevation-directions">
        <span>西</span><span><ArrowUp :size="12"/> 规划图上北下南</span><span>东</span>
      </div>
      <div :key="layout.code" class="elevation-body" :style="{'--home-columns':layout.columns.length}">
        <div class="elevation-headings">
          <div class="elevation-row elevation-groups">
            <span>楼层</span>
            <span v-for="group in layout.groups" :key="group.unit" :style="{gridColumn:'span '+group.span}">
              {{group.wing}}{{group.wing && group.unit!=='0' ? ' · ' : ''}}{{group.unit==='0' ? '住宅' : group.unit+'单元'}}
            </span>
          </div>
          <div class="elevation-row elevation-sides">
            <span></span>
            <span v-for="(column,index) in layout.columns" :key="index">{{column.side}}</span>
          </div>
        </div>
        <div v-for="floor in floors" :key="floor.number" class="elevation-row elevation-storey" :data-storey="floor.number">
          <strong class="elevation-floor">{{floor.number}}层</strong>
          <template v-for="(room,index) in floor.homes" :key="index">
            <button v-if="room" type="button" class="elevation-home status-color" :class="[statusColor(room).toLowerCase(),{'elevation-picked':selectedId===room.id}]"
              :disabled="!visible.has(room.id)" :aria-pressed="selectedId===room.id"
              :aria-label="[room.number,layout.columns[index].wing,layout.columns[index].side,layout.columns[index].area+'㎡',statusText(room)].filter(Boolean).join('，')"
              @click="$emit('select',room)">
              <strong>{{room.number}}</strong>
              <span class="elevation-area">{{layout.columns[index].area}}㎡</span>
              <small>{{statusText(room)}}</small>
            </button>
            <span v-else class="elevation-missing" aria-label="该层此格暂无住宅记录">—</span>
          </template>
        </div>
      </div>
      <p class="elevation-source">模拟户位与出售面积，仅用于演示。</p>
  </aside>
</template>

<style scoped>
.elevation{min-width:0;border:1px solid var(--line);border-radius:12px;background:var(--light);overflow:hidden}
.elevation-directions{display:flex;align-items:center;justify-content:space-between;padding:7px 13px;background:var(--light);color:var(--soft);font-size:11px;font-weight:700}
.elevation-directions span:nth-child(2){display:flex;align-items:center;gap:3px;font-weight:500;color:var(--muted)}
.elevation-body{position:relative;max-height:clamp(320px,55vh,570px);overflow:auto;overscroll-behavior:contain;padding:0 7px 6px;background:var(--card);border-block:1px solid var(--line);scrollbar-width:thin}
.elevation-headings{position:sticky;top:0;z-index:2;background:var(--card);padding-top:5px;padding-bottom:3px}
.elevation-row{display:grid;grid-template-columns:clamp(29px,7vw,41px) repeat(var(--home-columns),minmax(0,1fr));gap:4px}
.elevation-groups,.elevation-sides{text-align:center;font-size:11px;color:var(--soft);line-height:1.3}
.elevation-groups span{padding:6px 1px;border-radius:4px;background:var(--blue-bg);color:var(--blue);font-weight:720}
.elevation-sides span{padding:4px 0}
.elevation-storey{padding:4px 0;border-top:1px solid var(--line)}
.elevation-floor,.elevation-missing{display:grid;place-items:center;text-align:center;font-size:11px;color:var(--soft)}
.elevation-home{min-width:0;min-height:57px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:1px;padding:3px 1px;border:1px solid color-mix(in srgb,var(--status-accent,var(--line)) 24%,var(--line));border-radius:5px;border-top:2px solid var(--status-accent,var(--line));background:var(--status-bg,var(--light));color:var(--text);font-variant-numeric:tabular-nums}
.elevation-home strong{max-width:100%;overflow-wrap:anywhere;font-size:clamp(10px,2.65vw,12px);line-height:1.2;font-weight:750}
.elevation-area{font-weight:700;font-size:11px;white-space:nowrap}
.elevation-home small{color:var(--status,var(--soft));font-size:10px;line-height:1.15}
.elevation-home:hover:not(:disabled),.elevation-picked{outline:2px solid var(--blue);outline-offset:-2px}
.elevation-home:disabled{opacity:.35;cursor:default}
.elevation-source{padding:8px 12px 11px;color:var(--muted);font-size:11px;line-height:1.6}
@media(max-width:480px){.elevation-row{gap:3px}.elevation-body{max-height:410px}.elevation-floor{font-size:10px}}
</style>
