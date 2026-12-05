import { lazy, Suspense, useMemo, useState } from 'react'
import { ApiError, apiStatusMessage } from '../../../shared/api/client'
import { EmptyState } from '../../../shared/ui/EmptyState'
import { formatNumber as fmt, formatPercent as pct } from '../../../shared/lib/formatNumber'
import { useMarketData } from './marketQueries'
import type { Channel, Mode, StandardCombination, StandardRankingItem } from './marketApi'

const channels: Array<{ value: Channel; label: string }> = [
  { value: 'all', label: '全部市场' }, { value: '男频', label: '男频' }, { value: '女频', label: '女频' },
]
const palette = ['#7666e8', '#ea91ad', '#63b7a4', '#efb45d', '#5e9cdd', '#9a7ad9', '#e87970', '#84bd72']
const GenreDonuts = lazy(() => import('./MarketGenreChart').then(module => ({ default: module.MarketGenreChart })))
type RankItem = { label: string; count: number; rate: number | null; dimension?: string }
function Panel({ title, eyebrow, note, children, className = '' }: { title: string; eyebrow: string; note?: string; children: React.ReactNode; className?: string }) {
  return <section className={`market-panel ${className}`}><div className="panel-head"><div><span className="panel-eyebrow">{eyebrow}</span><h2>{title}</h2></div>{note && <span className="panel-note">{note}</span>}</div>{children}</section>
}
function ErrorNotice({ error, onRetry }: { error: Error; onRetry: () => void }) {
  const status = error instanceof ApiError ? error.status : 0
  return <div className="market-error"><span className="error-mark">!</span><div><strong>这部分数据暂时无法加载</strong><p>{error instanceof ApiError ? (status ? `${apiStatusMessage(status)} ${error.message}` : error.message) : error.message}</p></div><button className="button button-quiet" onClick={onRetry}>重试</button></div>
}
function LoadingBlock() { return <div className="market-loading"><span /><span /><span /><small>正在读取真实市场样本…</small></div> }

function RankingList({ items, denominator }: { items: RankItem[]; denominator: number }) {
  if (!items.length) return <EmptyState title="当前范围暂无可展示项目" description="样本中没有符合条件的内容元素。" />
  const max = Math.max(1, ...items.map(item => item.count))
  return <ol className="ranking-list">{items.slice(0, 10).map((item, index) => <li key={`${item.label}-${index}`}><span className="rank-index">{String(index + 1).padStart(2, '0')}</span><div className="rank-main"><div className="rank-label"><strong>{item.label}</strong>{item.dimension && <span>{item.dimension}</span>}</div><div className="rank-track"><i style={{ width: `${Math.max(3, item.count / max * 100)}%`, background: palette[index % palette.length] }} /></div></div><div className="rank-value"><b>{fmt(item.count)}</b><small>部 · {pct(item.rate)} · 分母 {fmt(denominator)}</small></div></li>)}</ol>
}
function CombinationGrid({ items, denominator }: { items: StandardCombination[]; denominator: number }) {
  if (!items.length) return <EmptyState title="暂未发现达到展示门槛的组合" description="当前组合接口只返回至少共同出现在 3 部作品中的标准特征组合。" />
  const top = items.slice(0, 18)
  const max = Math.max(...top.map(row => row.covered_work_count), 1)
  return <div className="combo-grid">{top.map((item, i) => {
    const intensity = Math.min(1, item.covered_work_count / max)
    return <div className="combo-tile" key={`${item.standard_concepts}-${i}`} style={{ background: `color-mix(in srgb, ${palette[i % palette.length]} ${9 + intensity * 15}%, white)`, borderColor: `color-mix(in srgb, ${palette[i % palette.length]} ${14 + intensity * 26}%, white)` }} title={`${item.standard_concepts}；共同覆盖 ${item.covered_work_count} 部作品，占样本 ${pct(item.sample_coverage_rate)}。共同出现仅描述标注覆盖，不代表偏好或因果。`}><span>{item.standard_concepts}</span><b>{fmt(item.covered_work_count)} <small>部</small></b><small>{pct(item.sample_coverage_rate)} / {fmt(denominator)} 部样本</small></div>
  })}</div>
}

export function MarketPage() {
  const [channel, setChannel] = useState<Channel>('all')
  const [mode, setMode] = useState<Mode>('formal')
  const data = useMarketData(channel, mode)
  const maleGenres = data.genres.data?.category_l1 ?? []
  const femaleGenres = data.genres.data?.category_l2 ?? []
  const standard = data.standard.data
  const rawTags = data.tags.data
  const ranking = useMemo(() => (data.ranking.data?.items ?? []).slice(0, 10).map((item: StandardRankingItem) => ({ label: item.standard_concept, count: item.covered_work_count, rate: item.sample_coverage_rate, dimension: item.dimension })), [data.ranking.data])
  const rawRanking: RankItem[] = (rawTags?.items ?? []).slice(0, 10).map(item => ({ label: item.tag, count: item.work_count, rate: rawTags?.tag_coverage_denominator ? item.work_count / rawTags.tag_coverage_denominator : null }))
  const scopeCount = channel === '男频' ? data.workbench.data?.male_sample_count : channel === '女频' ? data.workbench.data?.female_sample_count : data.workbench.data?.sample_count
  const retry = () => { void data.refetchAll() }
  const genreError = data.genres.error
  const tagError = data.tags.error
  const standardError = data.standard.error ?? data.ranking.error ?? data.combinations.error
  const overallError = data.workbench.error
  const genreTotal = (channel === '男频' ? maleGenres : channel === '女频' ? femaleGenres : [...maleGenres, ...femaleGenres]).reduce((sum, item) => sum + item.work_count, 0)
  const rawDenominator = rawTags?.tag_coverage_denominator ?? 0
  const displayedTagCount = rawTags?.items.length ?? 0
  const observedConceptCount = data.dimensions.data?.items.reduce((sum, row) => sum + Number(row.observed_concept_count ?? 0), 0)

  return <div className="market-page">
    <div className="market-hero"><div className="hero-glow" /><div className="market-hero-copy"><div className="eyebrow"><span className="live-dot" /> NOVELSCOPE · 市场观察</div><h1>看见故事市场的<br/><em>整体脉动</em></h1><p>从四个平台的真实作品样本出发，发现题材分布与内容元素的共现线索。</p><div className="hero-footnote">覆盖番茄 · 起点 · 七猫 · 晋江 <span>仅描述当前数据样本</span></div></div><div className="hero-art" aria-hidden="true"><div className="art-orbit orbit-one"/><div className="art-orbit orbit-two"/><div className="art-core">N<span>✦</span></div><i className="art-star star-a">✦</i><i className="art-star star-b">✧</i><i className="art-star star-c">✦</i></div></div>
    <div className="market-toolbar"><div className="channel-tabs" role="tablist" aria-label="频道范围">{channels.map(item => <button role="tab" aria-selected={channel === item.value} className={channel === item.value ? 'active' : ''} key={item.value} onClick={() => setChannel(item.value)}>{item.label}</button>)}</div><div className="toolbar-right"><label className="mode-label" htmlFor="market-mode">标准特征口径</label><select id="market-mode" value={mode} onChange={event => setMode(event.target.value as Mode)}><option value="formal">正式统计</option><option value="trial">试验统计</option></select><button className="refresh-button" onClick={retry} disabled={data.isLoading} aria-label="刷新市场数据">↻ <span>刷新</span></button></div></div>
    {overallError && <ErrorNotice error={overallError} onRetry={retry} />}
    <section className="metric-grid" aria-label="市场整体概况">
      <article className="metric-card metric-primary"><span className="metric-kicker">整体样本</span><div className="metric-number">{fmt(scopeCount)}</div><strong>样本作品</strong><p>{data.workbench.data?.sample_scope ?? '当前已导入作品样本；数量按作品记录统计。'}</p><span className="metric-deco">✧</span></article>
      <article className="metric-card"><span className="metric-kicker">题材覆盖</span><div className="metric-number">{data.genres.isLoading ? '…' : fmt(channel === '男频' ? maleGenres.length : channel === '女频' ? femaleGenres.length : maleGenres.length + femaleGenres.length)}</div><strong>已确认题材项</strong><p>对应 {fmt(genreTotal)} 部作品的题材分类记录</p><span className="metric-icon genre-icon">◉</span></article>
      <article className="metric-card"><span className="metric-kicker">平台原始标签</span><div className="metric-number">{data.tags.isLoading ? '…' : fmt(displayedTagCount)}</div><strong>当前排名标签</strong><p>接口最多返回 12 项；标签按跨平台同名合并</p><span className="metric-icon tag-icon">#</span></article>
      <article className="metric-card"><span className="metric-kicker">标准内容特征</span><div className="metric-number">{observedConceptCount === undefined ? '—' : fmt(observedConceptCount)}</div><strong>样本中出现的概念</strong><p>{standard ? `${fmt(standard.feature_relation_count)} 条关系 · ${mode === 'formal' ? '正式' : '试验'}口径` : '标准特征接口数据'}</p><span className="metric-icon feature-icon">✦</span></article>
    </section>
    <div className="market-grid-two">
      <Panel title="题材市场分布" eyebrow="GENRE LANDSCAPE" note="已确认统一题材 · 按频道分别统计" className="genre-panel">
        {genreError ? <ErrorNotice error={genreError} onRetry={() => void data.genres.refetch()} /> : data.genres.data && genreTotal === 0 ? <EmptyState title="当前范围没有已确认题材" description={data.genres.data.classification_source_note} /> : <><Suspense fallback={<div className="genre-chart-wrap" style={{ minHeight: 360 }} />}><GenreDonuts male={maleGenres} female={femaleGenres} selected={channel} /></Suspense><p className="panel-footnote">题材分布使用已确认统一分类字段；当前频道内未确认类别不会映射成题材。{data.genres.data?.classification_source_note}</p></>}
      </Panel>
      <Panel title="标准内容特征覆盖" eyebrow="STANDARD FEATURES" note={`${mode === 'formal' ? '正式' : '试验'}统计 · 不代表热度`}>
        {standardError ? <ErrorNotice error={standardError} onRetry={() => { void data.ranking.refetch(); void data.standard.refetch() }} /> : data.ranking.isLoading ? <LoadingBlock /> : <RankingList items={ranking} denominator={standard?.sample_work_count ?? 0} />}
        <p className="panel-footnote">按当前频道样本中带有该标准特征的作品数排序；比例分母为标准特征分析的频道样本作品数。</p>
      </Panel>
    </div>
    <div className="market-grid-two lower-grid">
      <Panel title="平台原始小标签" eyebrow="PLATFORM TAGS" note="独立来源体系 · 不与标准特征合并">
        {tagError ? <ErrorNotice error={tagError} onRetry={() => void data.tags.refetch()} /> : data.tags.isLoading ? <LoadingBlock /> : <RankingList items={rawRanking} denominator={rawDenominator} />}
        <p className="panel-footnote">覆盖数按去重作品统计；比例分母为有可分析原始标签的作品样本数。{rawTags?.count_note}</p>
      </Panel>
      <Panel title="常见内容元素组合" eyebrow="CO-OCCURRENCE" note="标准概念 · 同一作品共现">
        {data.combinations.error ? <ErrorNotice error={data.combinations.error} onRetry={() => void data.combinations.refetch()} /> : data.combinations.isLoading ? <LoadingBlock /> : <CombinationGrid items={data.combinations.data?.items ?? []} denominator={standard?.sample_work_count ?? 0} />}
        <p className="panel-footnote">共现指标准概念同时标注在相同作品中。共同出现不代表读者偏好、内容质量或因果关系；正式/试验口径不可混用。</p>
      </Panel>
    </div>
    <footer className="market-footer">数据范围：番茄、起点、七猫、晋江已导入作品样本 · 频道筛选由作品性别/关系分类决定 · 标准特征统计口径：{mode} · 本次页面请求实时读取</footer>
  </div>
}
