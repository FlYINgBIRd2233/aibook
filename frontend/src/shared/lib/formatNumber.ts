export function formatNumber(value?: number | null): string {
  return typeof value === 'number' ? new Intl.NumberFormat('zh-CN').format(value) : '—'
}

export function formatPercent(value?: number | null): string {
  return typeof value === 'number' ? `${(value * 100).toFixed(1)}%` : '—'
}
