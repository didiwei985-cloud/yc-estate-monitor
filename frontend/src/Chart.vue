<script setup lang="ts">
import { nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { use } from 'echarts/core'
import { init } from 'echarts/core'
import { LineChart, PieChart, BarChart } from 'echarts/charts'
import { GridComponent, LegendComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import type { EChartsType } from 'echarts/core'

use([LineChart, PieChart, BarChart, GridComponent, TooltipComponent, LegendComponent, CanvasRenderer])
const props = defineProps<{ option: any; label: string }>()
const el = ref<HTMLElement>()
let chart: EChartsType | undefined
let resize: ResizeObserver | undefined
function update() { chart?.setOption(props.option, true) }
onMounted(() => {
  if (!el.value) return
  chart = init(el.value)
  update()
  resize = new ResizeObserver(() => chart?.resize())
  resize.observe(el.value)
})
watch(() => props.option, () => nextTick(update))
onUnmounted(() => { resize?.disconnect(); chart?.dispose() })
</script>

<template><div ref="el" class="chart" role="img" :aria-label="label"></div></template>
