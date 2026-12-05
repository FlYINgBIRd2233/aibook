import { useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Modal, message } from 'antd'
import { creationApi, type SavedWorkListItem } from '../create/creationApi'
import { useWritingDraftStore } from '../../../stores/writingDraftStore'

const PAGE_SIZE = 10
const strategies: Record<string, string> = { heat: '热度优先', robust: '稳健优先', innovation: '创新优先', explore: '新趋势探索' }
type HistoryRow = { key: string; saved: boolean; title: string; body: string; channel?: string; genre: string; subcategory: string; strategy: string; time: string; config: Record<string, unknown>; work?: SavedWorkListItem }
const configContext = (config: Record<string, unknown>) => (config.creation_context ?? config) as { channel?: string; genre?: string; display_name?: string; strategy?: string } | undefined
const dateLabel = (value: string) => value ? new Date(value).toLocaleString() : '本次浏览器会话中，时间未记录'
const temporaryKey = (text: string, generatedAt: string) => {
  let hash = 2166136261
  for (const char of `${generatedAt}:${text}`) hash = Math.imul(hash ^ char.charCodeAt(0), 16777619)
  return `temporary-${(hash >>> 0).toString(36)}`
}

export function CreationHistoryPage() {
  const navigate = useNavigate()
  const generated = useWritingDraftStore(state => state.draft.generated)
  const savedWorkId = useWritingDraftStore(state => state.draft.savedWorkId)
  const [hiddenKeys, setHiddenKeys] = useState<Set<string>>(() => {
    try { return new Set(JSON.parse(localStorage.getItem('novelscope.hidden-history') ?? '[]') as string[]) } catch { return new Set() }
  })
  const works = useQuery({ queryKey: ['writing-works'], queryFn: ({ signal }) => creationApi.list(signal), retry: false })
  const [search, setSearch] = useState('')
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [channel, setChannel] = useState('')
  const [genre, setGenre] = useState('')
  const [strategy, setStrategy] = useState('')
  const [status, setStatus] = useState<'all' | 'saved' | 'temporary'>('all')
  const [sort, setSort] = useState<'newest' | 'oldest'>('newest')
  const [page, setPage] = useState(1)

  const rows = useMemo(() => {
    const savedRows: HistoryRow[] = (works.data?.items ?? []).map(work => {
      const context = configContext(work.configuration)
      return { key: `saved-${work.work_id}`, saved: true, title: work.title, body: work.body, channel: work.channel ?? context?.channel, genre: work.genre || context?.genre || '', subcategory: context?.display_name ?? '', strategy: work.strategy || context?.strategy || '', time: work.generation_metadata?.generated_at ?? work.created_at ?? '', config: work.configuration, work }
    })
    const hasPersistedMatch = Boolean(generated && savedWorkId && savedRows.some(row => row.work?.work_id === savedWorkId))
    const generatedConfig = generated?.configuration
    const generatedContext = generatedConfig ? configContext(generatedConfig) : undefined
    const temporaryRow: HistoryRow | null = generated && !hasPersistedMatch ? {
      key: temporaryKey(generated.text, String((generatedConfig?.generation_metadata as { generated_at?: string } | undefined)?.generated_at ?? '')), saved: false, title: generatedContext?.display_name || '本次会话生成内容', body: generated.text,
      channel: generatedContext?.channel, genre: generatedContext?.genre ?? '', subcategory: generatedContext?.display_name ?? '', strategy: generatedContext?.strategy ?? '',
      time: (generatedConfig?.generation_metadata as { generated_at?: string } | undefined)?.generated_at ?? '', config: generatedConfig ?? {},
    } : null
    return temporaryRow ? [...savedRows, temporaryRow] : savedRows
  }, [works.data, generated, savedWorkId])

  const deleteHistoryEntry = (row: HistoryRow) => Modal.confirm({
    title: '从创作历史中删除这条记录？', okText: '删除历史记录', cancelText: '保留', okButtonProps: { danger: true },
    content: row.saved ? '此操作只会在当前浏览器隐藏这条历史记录。已保存的作品仍保留在“我的作品”中。' : '此操作只会隐藏本次会话的临时记录，不会影响作品库。',
    onOk: () => {
      const next = new Set(hiddenKeys); next.add(row.key)
      try { localStorage.setItem('novelscope.hidden-history', JSON.stringify([...next])) }
      catch { message.error('无法保存历史隐藏状态，请检查浏览器存储设置。'); throw new Error('History hide state could not be persisted') }
      setHiddenKeys(next); message.success('已从创作历史中隐藏。')
    },
  })

  const visibleRows = rows.filter(row => !hiddenKeys.has(row.key))
  const genreOptions = [...new Set(visibleRows.map(row => row.genre).filter(Boolean))].sort()
  const filtered = visibleRows.filter(row => {
    const q = search.trim().toLocaleLowerCase()
    const day = row.time.slice(0, 10)
    return (!q || row.title.toLocaleLowerCase().includes(q) || row.body.toLocaleLowerCase().includes(q) || row.work?.work_id.toString().includes(q))
      && (!from || (day && day >= from)) && (!to || (day && day <= to)) && (!channel || row.channel === channel)
      && (!genre || row.genre === genre) && (!strategy || row.strategy === strategy)
      && (status === 'all' || (status === 'saved' ? row.saved : !row.saved))
  }).sort((a, b) => sort === 'newest' ? b.time.localeCompare(a.time) : a.time.localeCompare(b.time))
  const pages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE))
  const visible = filtered.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE)

  return <section className="my-works-page history-page">
    <header className="page-heading"><div><span className="create-eyebrow">NOVELSCOPE · ACTIVITY</span><h1 className="reader-headline">创作历史</h1><p>历史中的已保存作品来自作品库；临时生成内容只在本次浏览器会话可用，不代表已保存。</p></div><Link className="reader-link" to="/user/create">开始创作</Link></header>
    <div className="history-data-note">系统没有持久化生成失败事件。刷新或关闭浏览器后，不会显示未保存且不在当前会话中的内容。</div>
    <section className="work-filter-panel" aria-label="创作历史筛选">
      <label>搜索标题、正文或 ID<input value={search} onChange={event => { setSearch(event.target.value); setPage(1) }} placeholder="搜索创作记录" /></label>
      <label>频道<select value={channel} onChange={event => { setChannel(event.target.value); setPage(1) }}><option value="">全部</option><option value="male">男频</option><option value="female">女频</option></select></label>
      <label>题材<select value={genre} onChange={event => { setGenre(event.target.value); setPage(1) }}><option value="">全部题材</option>{genreOptions.map(value => <option key={value}>{value}</option>)}</select></label>
      <label>策略<select value={strategy} onChange={event => { setStrategy(event.target.value); setPage(1) }}><option value="">全部策略</option>{Object.entries(strategies).map(([key, value]) => <option key={key} value={key}>{value}</option>)}</select></label>
      <label>开始日期<input type="date" value={from} onChange={event => { setFrom(event.target.value); setPage(1) }} /></label><label>结束日期<input type="date" value={to} onChange={event => { setTo(event.target.value); setPage(1) }} /></label>
      <label>保存状态<select value={status} onChange={event => { setStatus(event.target.value as typeof status); setPage(1) }}><option value="all">全部</option><option value="saved">已保存</option><option value="temporary">本次会话临时内容</option></select></label>
      <label>排序<select value={sort} onChange={event => setSort(event.target.value as typeof sort)}><option value="newest">时间由新到旧</option><option value="oldest">时间由旧到新</option></select></label>
      <button className="reader-link" onClick={() => { setSearch(''); setFrom(''); setTo(''); setChannel(''); setGenre(''); setStrategy(''); setStatus('all'); setSort('newest'); setPage(1) }}>清空筛选</button>
    </section>
    {works.isLoading && <p className="create-hint">正在读取创作记录…</p>}
    {works.error && <div className="create-alert create-alert-warning" role="alert"><b>!</b><div><strong>历史记录暂时无法加载</strong><p>{works.error.message}</p></div><button className="create-secondary" onClick={() => void works.refetch()}>重试</button></div>}
    {works.data && <><p className="works-result-count">共 {filtered.length} 条记录</p>{visible.length ? <div className="history-list">{visible.map(row => {
      const selection = row.config.final_selection as { platform_original_tags?: Array<{ tag?: string }>; selected_features?: Array<{ name?: string; feature_name?: string; feature_id?: string }> } | undefined
      return <article className="history-row" key={row.key}>
        <div className="history-row-heading"><div><h2>{row.title}</h2><p>{row.channel === 'female' ? '女频' : row.channel === 'male' ? '男频' : '频道未记录'} · {[row.genre, row.subcategory].filter(Boolean).join(' / ') || '题材未记录'} · {strategies[row.strategy] ?? '策略未记录'}</p></div><span className={`reader-status ${row.saved ? 'is-saved' : ''}`}>{row.saved ? `已保存 · ID ${row.work?.work_id}` : '本次会话临时内容 · 未保存'}</span></div>
        <p className="history-meta">创作时间：{dateLabel(row.time)} · {row.body ? `${[...row.body].filter(char => !/\s/.test(char)).length.toLocaleString()} 字` : '正文为空'}</p>
        <details className="reader-configuration"><summary>查看创作配置与最终选择</summary><dl><div><dt>用户要求</dt><dd>{String(row.config.user_prompt ?? row.config.user_requirements ?? '未记录')}</dd></div><div><dt>平台原始标签</dt><dd>{selection?.platform_original_tags?.map(item => item.tag).filter(Boolean).join('、') || '未选择'}</dd></div><div><dt>标准内容特征</dt><dd>{selection?.selected_features?.map(item => item.name ?? item.feature_name ?? item.feature_id ?? '').filter(Boolean).join('、') || '未选择'}</dd></div></dl></details>
        <div className="work-card-actions">{row.saved && row.work ? <><button className="reader-link" onClick={() => navigate(`/user/works/${row.work?.work_id}/read`)}>查看正文</button><button className="reader-link" onClick={() => navigate(`/user/works/${row.work?.work_id}/continue`)}>基于此记录继续创作</button></> : <button className="reader-link" onClick={() => navigate('/user/works/read', { state: { generated: { text: row.body, model: String(row.config.generation_metadata ? (row.config.generation_metadata as { model?: string }).model ?? '' : ''), configuration: row.config, title: row.title, genre: row.genre, strategy: row.strategy } } })}>查看临时正文</button>}<button className="reader-link history-delete" onClick={() => deleteHistoryEntry(row)}>从历史中删除</button></div>
      </article>
    })}</div> : <div className="user-empty">{works.data.items.length || generated ? '没有符合筛选条件的创作记录。' : '当前会话还没有生成内容，也没有已保存作品。'}</div>}{filtered.length > PAGE_SIZE && <div className="works-pagination"><button className="reader-link" disabled={page <= 1} onClick={() => setPage(value => value - 1)}>上一页</button><span>第 {page} / {pages} 页</span><button className="reader-link" disabled={page >= pages} onClick={() => setPage(value => value + 1)}>下一页</button></div>}</>}
  </section>
}
