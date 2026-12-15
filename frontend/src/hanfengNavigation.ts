import type { LocationQuery } from 'vue-router'
import { planBuildingCode, planPoints } from './hanfengPlan'
import { roomFloorLabel } from './roomPosition'
import type { Row } from './state'

const buildingCodes = new Set(planPoints.map(point => point.code))

export function roomRouteTarget(query: LocationQuery) {
  return {
    room: typeof query.room === 'string' && /^(?:\d{1,20}|demo-b[1-8]-\d{4})$/.test(query.room) ? query.room : undefined,
    floor: typeof query.floor === 'string' && query.floor.length <= 32 ? query.floor : undefined,
    day: typeof query.day === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(query.day) ? query.day : undefined,
  }
}

export function planBuildingTarget(query: LocationQuery) {
  const code = typeof query.building === 'string' ? query.building.normalize('NFKC').toUpperCase().trim() : ''
  return buildingCodes.has(code) ? code : ''
}

export function planLocation(buildingName: unknown, room?: Row, floor?: string, day?: string) {
  const code = typeof buildingName === 'string' && planBuildingCode(buildingName)
  if (!code || !buildingCodes.has(code)) return null
  return {name:'focus', query:{view:'plan', building:code, room:room?.id as string | undefined,
    floor:room ? roomFloorLabel(room) ?? undefined : floor || undefined, day:day || undefined}}
}
