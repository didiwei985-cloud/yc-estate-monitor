// Fictional coordinates in the public demo SVG. Never map live project names here.
import { hanfengSaleAreas } from './hanfengSaleAreas'

export const planReference = { width: 1200, height: 880 }
export const planAreas = ['A','B','C','D'] as const
export type PlanArea = typeof planAreas[number]
export const planPoints = planAreas.flatMap((area, i) => [1, 2].map(number => {
  const code = area + number
  const x = 310 + 580 * (i % 2)
  const y = 135 + 420 * Math.floor(i / 2) + 165 * (number - 1)
  const saleAreas = hanfengSaleAreas[code] ?? []
  return { code, area, x, y, saleAreas, distinctSaleAreas: [...new Set(saleAreas)] }
}))

export function planBuildingCode(name: string) {
  const match = /^示例 ([A-D][12])号楼$/.exec(name.normalize('NFKC'))
  return match?.[1] ?? null
}
