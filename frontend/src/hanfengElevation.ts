import { planBuildingCode } from './hanfengPlan'
import { hanfengSaleAreas } from './hanfengSaleAreas'
import type { Row } from './state'

// Demo homes are numbered from east to west.
const doorPatterns = [['2/04', '2/03', '1/02', '1/01']]

export type HanfengHomePosition = {
  unit: string | null
  wing: string
  side: string
  buildingSide: string
  area: number
  confirmed: boolean
}

function homeKey(room: Row) {
  const number = String(room.number ?? '').normalize('NFKC').trim()
  const match = /^(?:([0-9]+)\s*单元\s*[-‐‑–—]\s*)?([0-9]{3,4})$/.exec(number)
  if (!match || Number(match[2].slice(0, -2)) !== room.floor) return null
  const prefix = match[1] ? String(Number(match[1])) : null
  if (prefix && room.unit && prefix !== room.unit) return null
  return (prefix || room.unit || '0') + '/' + match[2].slice(-2)
}

export function buildHanfengElevation(name: string, rooms: Row[]) {
  const code = planBuildingCode(name)
  const areas = code && hanfengSaleAreas[code]
  if (!areas || !areas.length) return null

  const byFloor = new Map<number, Map<string, Row>>()
  for (const room of rooms) {
    if (room.usage !== '住宅') continue
    const key = homeKey(room)
    if (!key || !Number.isInteger(room.floor) || room.floor < 1) return null
    const floor = byFloor.get(room.floor) ?? new Map<string, Row>()
    if (floor.has(key)) return null
    floor.set(key, room)
    byFloor.set(room.floor, floor)
  }

  const floorEntries = [...byFloor].sort(([a], [b]) => b - a)
  const keys = new Set(floorEntries.flatMap(([, entries]) => [...entries.keys()]))
  const pattern = doorPatterns.find(doors =>
    doors.length === areas.length && doors.length === keys.size && doors.every(key => keys.has(key)) &&
    floorEntries.some(([, entries]) => entries.size === doors.length))
  if (!pattern) return null

  const confirmed = false
  const unitIds = [...new Set(pattern.map(key => key.split('/')[0]))]
  const groups = unitIds.map((unit, index) => ({
    unit,
    span: pattern.filter(key => key.startsWith(unit + '/')).length,
    wing: unitIds.length === 1 ? '' : index === 0 ? '西侧' : index === unitIds.length - 1 ? '东侧' : '中间',
  }))
  const columns: HanfengHomePosition[] = pattern.map((key, index) => {
    const [unit, door] = key.split('/')
    const group = groups.find(entry => entry.unit === unit)!
    return {
      unit:unit === '0' ? null : unit,
      wing:group.wing,
      side:group.span === 1 ? '单户' : ['01','03'].includes(door) ? '东户' : '西户',
      buildingSide:pattern.length === 1 ? '单户' : index === 0 ? '西边户' : index === pattern.length - 1 ? '东边户' : '中间户',
      area:areas[index],
      confirmed,
    }
  })
  const positions = new Map<string, HanfengHomePosition>()
  const floors = floorEntries.map(([number, entries]) => ({
    number,
    homes:pattern.map((key, index) => {
      const room = entries.get(key)
      if (room) positions.set(room.id, columns[index])
      return room ?? null
    }),
  }))
  return {code, confirmed, groups, columns, floors, positions}
}

export type HanfengElevation = NonNullable<ReturnType<typeof buildHanfengElevation>>
