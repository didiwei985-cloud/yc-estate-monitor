import { defineStore } from 'pinia'
import type { HanfengHomePosition } from './hanfengElevation'
import type { PlanArea } from './hanfengPlan'

export type Row = Record<string, any>
export const statuses: Record<string, string> = {
  AVAILABLE: '可售', SUBSCRIBED: '已预定', FILED: '已备案', SIGNED: '已签约',
  SOLD: '已售', UNKNOWN: '未知', RELOCATION: '回迁', SELF_USE: '自用',
  MORTGAGED: '抵押', RESTRICTED: '限制销售', SEALED: '查封', CLEAR: '无此标记'
}
export const colors: Record<string, string> = {
  AVAILABLE: '#22c55e', FILED: '#2563eb', SIGNED: '#60a5fa', SOLD: '#ef4444',
  SUBSCRIBED: '#f59e0b', UNKNOWN: '#9ca3af', RELOCATION: '#a78bfa', SELF_USE: '#64748b'
}
export const source = 'http://wangqian.ycfgj.com:8081/HPMS/ProjectInfoList.ASPX'
export function timestamp(value?: string | null, dateOnly = false) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai', dateStyle: 'medium', ...(dateOnly ? {} : { timeStyle: 'short' })
  }).format(date)
}
export const digits = (value?: number | null) => value == null ? '—' : new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 }).format(value)
export const price = (value?: number | null) => value == null ? '—' : '¥' + digits(value)
export const jobStatus: Record<string, string> = {
  queued: '排队中', running: '采集中', paused: '已暂停', canceling: '正在取消', cancelled: '已取消', success: '成功',
  partial: '部分成功', failed: '失败', interrupted: '已中断', blocked: '访问受限'
}
function defaultMatchFilters() {
  return {
    district:'all' as 'all' | PlanArea, selectedAreas:[] as number[], building:'',
    floor:null as number | null, totalFloors:null as number | null,
    side:'', buildingSide:'', status:'AVAILABLE', savedOnly:false, page:1,
  }
}
export const useWorkspace = defineStore('workspace', {
  state: () => ({
    mode: 'demo' as string,
    theme: localStorage.getItem('estate-theme') || 'system',
    status: {} as Row,
    revision: 0,
    notice: '',
    room: '' as string,
    roomSnapshot: null as Row | null,
    roomPlanPosition: null as HanfengHomePosition | null,
    comparison: [] as string[],
    matchFilters: defaultMatchFilters(),
  }),
  actions: {
    endpoint(path: string, values: Record<string, string | number | boolean | null | undefined> = {}) {
      const url = new URL('/api/v1' + path, window.location.origin)
      url.searchParams.set('mode', this.mode)
      for (const [name, value] of Object.entries(values)) {
        if (value !== undefined && value !== null && value !== '') url.searchParams.set(name, String(value))
      }
      return url.pathname + url.search
    },
    async request(path: string, values: Record<string, string | number | boolean | null | undefined> = {}, method = 'GET', payload?: unknown) {
      const response = await fetch(this.endpoint(path, values), {
        method, headers: payload !== undefined ? {'Content-Type': 'application/json'} : undefined,
        body: payload !== undefined ? JSON.stringify(payload) : undefined
      })
      if (!response.ok) {
        const failure = await response.json().catch(() => ({}))
        throw new Error(typeof failure.detail === 'string' ? failure.detail : '请求未完成，请核对输入后重试')
      }
      return response
    },
    async api(path: string, values: Record<string, string | number | boolean | null | undefined> = {}, method = 'GET', payload?: unknown) {
      return this.request(path, values, method, payload).then(response => response.json())
    },
    async refresh() {
      const mode = this.mode
      try {
        const result = await this.api('/system/status')
        if (mode === this.mode) this.status = result
      } catch {
        if (mode === this.mode) this.status = { source_state: 'error' }
      }
    },
    changed() {
      this.revision++
      void this.refresh()
    },
    setMode(mode: string) {
      if (mode === 'live' && !this.status.allow_live) return
      if (!['live','demo'].includes(mode) || mode === this.mode) return
      this.mode = mode
      this.comparison = []
      this.room = ''
      this.roomSnapshot = null
      this.resetMatchFilters()
      this.status = {}
      this.changed()
    },
    resetMatchFilters() {
      Object.assign(this.matchFilters, defaultMatchFilters())
    },
    setTheme(theme: string) {
      this.theme = theme
      localStorage.setItem('estate-theme', theme)
      document.documentElement.dataset.theme = theme
    },
    toggleCompare(id: string) {
      if (this.comparison.includes(id)) this.comparison = this.comparison.filter(value => value !== id)
      else if (this.comparison.length < 6) this.comparison.push(id)
      else this.notice = '最多可同时对比 6 套房源'
    },
    openRoom(id: string, snapshot?: Row, planPosition?: HanfengHomePosition) {
      this.roomSnapshot = snapshot || null
      this.roomPlanPosition = planPosition ?? null
      this.room = id
    },
    async download(path: string, body: unknown, file: string) {
      const response = await this.request(path, {}, 'POST', body)
      const url = URL.createObjectURL(await response.blob())
      const anchor = document.createElement('a')
      anchor.href = url
      anchor.download = file
      anchor.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    }
  },
})
