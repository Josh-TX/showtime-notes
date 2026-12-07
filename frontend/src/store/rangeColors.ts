// One color per song row in the copy-into-songs panel, cycling by row, so a timeline span can be matched to its row.
export const RANGE_COLORS = [
  '#e05050',
  '#f08a2c',
  '#e8d23a',
  '#3ecf5f',
  '#2cc8c8',
  '#4a8cf0',
  '#a060e0',
  '#f078b8',
] as const

export function rangeColor(index: number): string {
  return RANGE_COLORS[index % RANGE_COLORS.length]
}
