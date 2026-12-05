import test from 'node:test'
import assert from 'node:assert/strict'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'
import { after, before } from 'node:test'

let viteServer
before(async () => { viteServer = await createServer({ server: { middlewareMode: true } }) })
after(async () => { await viteServer?.close() })

test('formats market counts and percentages with existing display conventions', async () => {
  const { formatNumber, formatPercent } = await viteServer.ssrLoadModule('/src/shared/lib/formatNumber.ts')
  assert.equal(formatNumber(12345), '12,345')
  assert.equal(formatNumber(null), '—')
  assert.equal(formatPercent(0.125), '12.5%')
  assert.equal(formatPercent(undefined), '—')
})

test('resolves content tag source and gender filters with existing defaults', async () => {
  const { resolveContentTagFilters } = await viteServer.ssrLoadModule('/src/features/admin/pages/contentTagFilters.ts')
  assert.deepEqual(resolveContentTagFilters('author', 'female'), { source: 'author', gender: 'female' })
  assert.deepEqual(resolveContentTagFilters('standard', null), { source: 'new', gender: 'male' })
  assert.deepEqual(resolveContentTagFilters('unknown', 'other'), { source: 'all', gender: 'male' })
})

test('renders the shared empty state with supplied content', async () => {
  const { EmptyState } = await viteServer.ssrLoadModule('/src/shared/ui/EmptyState.tsx')
  const html = renderToStaticMarkup(createElement(EmptyState, { title: '没有结果', description: '请调整筛选条件。' }))
  assert.match(html, /没有结果/)
  assert.match(html, /请调整筛选条件。/)
  assert.match(html, /empty-state/)
})
