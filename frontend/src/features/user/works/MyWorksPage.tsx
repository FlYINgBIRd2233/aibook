import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link, useNavigate } from 'react-router-dom'
import { creationApi } from '../create/creationApi'
import type { SavedWorkListItem } from '../create/creationApi'

const PAGE_SIZE = 8
const strategies: Record<string, string> = { heat: '热度优先', robust: '稳健优先', innovation: '创新优先', explore: '新趋势探索' }
const activityTime = (work: SavedWorkListItem) => work.generation_metadata?.generated_at ?? work.created_at ?? ''
const labelTime = (value: string) => value ? new Date(value).toLocaleString() : '时间信息暂不可用'

export function MyWorksPage() {
  const navigate = useNavigate()
  const works = useQuery({ queryKey: ['writing-works'], queryFn: ({ signal }) => creationApi.list(signal), retry: false })
  const [search, setSearch] = useState('')
  const [genre, setGenre] = useState('')
  const [strategy, setStrategy] = useState('')
  const [channel, setChannel] = useState('')
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [sort, setSort] = useState<'created' | 'updated' | 'title'>('created')
  const [page, setPage] = useState(1)
  const [deleting, setDeleting] = useState<number | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)

  const genreOptions = useMemo(() => [...new Set((works.data?.items ?? []).map(item => item.genre).filter(Boolean))].sort(), [works.data])
  const filtered = useMemo(() => {
    const items = (works.data?.items ?? []).filter(item => {
      const q = search.trim().toLocaleLowerCase()
      const matchesSearch = !q || item.title.toLocaleLowerCase().includes(q) || String(item.work_id).includes(q)
      const time = activityTime(item).slice(0, 10)
      return matchesSearch && (!genre || item.genre === genre) && (!strategy || item.strategy === strategy) && (!channel || item.channel === channel) && (!from || (time && time >= from)) && (!to || (time && time <= to))
    })
    return items.sort((a, b) => sort === 'title' ? a.title.localeCompare(b.title) : sort === 'updated' ? (b.updated_at ?? '').localeCompare(a.updated_at ?? '') : activityTime(b).localeCompare(activityTime(a)))
  }, [works.data, search, genre, strategy, channel, from, to, sort])
  const pageCount = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE))
  const visible = filtered.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE)

  async function removeWork(item: SavedWorkListItem) {
    if (!window.confirm(`确定删除“${item.title}”（作品 ID ${item.work_id}）吗？此操作无法撤销。`)) return
    setDeleting(item.work_id); setActionError(null)
    try { await creationApi.remove(item.work_id); await works.refetch() }
    catch (cause) { setActionError(cause instanceof Error ? cause.message : '删除失败，请重试。') }
    finally { setDeleting(null) }
  }

  return <section className="my-works-page">
    <header className="page-heading"><div><span className="create-eyebrow">NOVELSCOPE · LIBRARY</span><h1 className="reader-headline">我的作品</h1><p>管理已保存作品。删除只作用于你的创作记录，不影响采集的市场作品或榜单数据。</p></div><Link className="reader-link" to="/user/create">继续创作</Link></header>
    <section className="work-filter-panel" aria-label="作品筛选">
      <label>搜索标题或作品 ID<input value={search} onChange={event => { setSearch(event.target.value); setPage(1) }} placeholder="输入标题或 ID" /></label>
      <label>频道<select value={channel} onChange={event => { setChannel(event.target.value); setPage(1) }}><option value="">全部</option><option value="male">男频</option><option value="female">女频</option></select></label>
      <label>题材<select value={genre} onChange={event => { setGenre(event.target.value); setPage(1) }}><option value="">全部题材</option>{genreOptions.map(value => <option key={value}>{value}</option>)}</select></label>
      <label>策略<select value={strategy} onChange={event => { setStrategy(event.target.value); setPage(1) }}><option value="">全部策略</option>{Object.entries(strategies).map(([key, value]) => <option key={key} value={key}>{value}</option>)}</select></label>
      <label>创作日期从<input type="date" value={from} onChange={event => { setFrom(event.target.value); setPage(1) }} /></label>
      <label>至<input type="date" value={to} onChange={event => { setTo(event.target.value); setPage(1) }} /></label>
      <label>排序<select value={sort} onChange={event => setSort(event.target.value as typeof sort)}><option value="created">创作时间</option><option value="updated">最近修改</option><option value="title">标题</option></select></label>
      <button className="reader-link" onClick={() => { setSearch(''); setGenre(''); setStrategy(''); setChannel(''); setFrom(''); setTo(''); setSort('created'); setPage(1) }}>清空筛选</button>
    </section>
    {works.isLoading && <p className="create-hint">正在读取已保存作品…</p>}
    {works.error && <div className="create-alert create-alert-warning" role="alert"><b>!</b><div><strong>作品列表暂时无法加载</strong><p>{works.error.message}</p></div><button className="create-secondary" onClick={() => void works.refetch()}>重试</button></div>}
    {actionError && <div className="create-alert create-alert-warning" role="alert"><b>!</b><div><strong>作品操作失败</strong><p>{actionError}</p></div></div>}
    {works.data && <><p className="works-result-count">共 {filtered.length} 条已保存作品</p>{visible.length ? <div className="works-grid">{visible.map(work => {
      const context = (work.configuration.creation_context ?? work.configuration) as { display_name?: string } | undefined
      const direction = [work.genre, context?.display_name].filter(Boolean).join(' · ') || '题材信息暂不可用'
      return <article className="work-card" key={work.work_id}>
        <h2>{work.title}</h2><p>{direction} · {work.character_count?.toLocaleString() ?? '—'} 字</p>
        <p>策略：{strategies[work.strategy ?? ''] ?? '未记录'} · {work.channel === 'female' ? '女频' : '男频'}<br />创作时间：{labelTime(activityTime(work))}<br />保存状态：已保存 · ID {work.work_id}</p>
        {work.updated_at && <p>最近修改：{labelTime(work.updated_at)}</p>}
        <div className="work-card-actions"><Link className="reader-link" to={`/user/works/${work.work_id}/read`}>阅读 / 编辑</Link><button className="reader-link" onClick={() => navigate(`/user/works/${work.work_id}/continue`)}>继续创作</button><button className="reader-link danger-link" disabled={deleting === work.work_id} onClick={() => void removeWork(work)}>{deleting === work.work_id ? '正在删除…' : '删除'}</button></div>
      </article>
    })}</div> : <div className="user-empty">{works.data.items.length ? '没有符合筛选条件的作品。' : '还没有已保存的作品。生成故事并保存后，它会出现在这里。'}</div>}
      {filtered.length > PAGE_SIZE && <div className="works-pagination"><button className="reader-link" disabled={page <= 1} onClick={() => setPage(value => value - 1)}>上一页</button><span>第 {page} / {pageCount} 页</span><button className="reader-link" disabled={page >= pageCount} onClick={() => setPage(value => value + 1)}>下一页</button></div>}
    </>}
  </section>
}
