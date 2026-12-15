import type { Row } from './state'

export function roomFloorLabel(room: Row): string | null {
  return room.graph_position?.floor_label ?? (room.floor ? room.floor+'层' : null)
}

// Older snapshots and in-flight crawls can omit the position stored in a public door number.
export function withRoomPosition(room: Row, floors?: number | null): Row {
  const number = String(room.number ?? '').normalize('NFKC').trim()
  const match = /^(?:([0-9]{1,3})\s*单元\s*[-‐‑–—]\s*)?([0-9]{3,4})$/.exec(number)
  const sourceUnit = String(room.unit ?? '').normalize('NFKC').trim()
  const unitDigits = /^([0-9]{1,3})(?:\s*单元)?$/.exec(sourceUnit)
  const unit = unitDigits ? String(Number(unitDigits[1])) : sourceUnit || (match?.[1] ? String(Number(match[1])) : null)
  if (room.graph_position || room.floor != null) return {...room,unit}
  const inferred = match ? Number(match[2].slice(0, -2)) : 0
  const floor = inferred > 0 && inferred <= (floors || 99) ? inferred : null
  return { ...room, unit, floor, floor_basis:floor !== null ? 'number' : null }
}
