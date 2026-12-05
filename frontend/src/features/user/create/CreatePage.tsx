import { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { ApiError, apiStatusMessage } from '../../../shared/api/client'
import { useWritingDraftStore, type WritingStrategy, type WritingStyle } from '../../../stores/writingDraftStore'
import { creationApi, strategies, type BriefFieldError, type OptionFeature, type OptionsResponse, type SavedWork } from './creationApi'

const strategyDescriptions: Record<WritingStrategy, string> = {
  heat: '优先参考当前市场表现突出的内容元素。',
  robust: '参考覆盖较广、表现相对稳定的内容元素。',
  innovation: '探索成熟内容与新作品元素的组合。',
  explore: '寻找新作品中值得尝试的内容方向。',
}
const MAX_TAGS = 15
const MAX_FEATURES = 12
const WRITING_STYLE_OPTIONS: { name: WritingStyle; description: string }[] = [
  { name: '\u723d\u611f\u53cd\u51fb\u578b', description: '\u7a81\u51fa\u538b\u8feb\u3001\u53cd\u51fb\u3001\u6253\u8138\u548c\u60c5\u7eea\u91ca\u653e' },
  { name: '\u60ac\u5ff5\u53cd\u8f6c\u578b', description: '\u57cb\u8bbe\u4fe1\u606f\u5dee\uff0c\u9010\u6b65\u63ed\u9732\u771f\u76f8\uff0c\u5f3a\u8c03\u610f\u5916\u53cd\u8f6c' },
  { name: '\u7ec6\u817b\u60c5\u611f\u578b', description: '\u901a\u8fc7\u4eba\u7269\u52a8\u4f5c\u3001\u5fc3\u7406\u548c\u7ec6\u8282\u4f20\u9012\u60c5\u7eea' },
  { name: '\u8f7b\u677e\u5e7d\u9ed8\u578b', description: '\u5229\u7528\u8bef\u4f1a\u3001\u53cd\u5dee\u3001\u5410\u69fd\u548c\u4eba\u7269\u4e92\u52a8\u5236\u9020\u8da3\u5473' },
  { name: '\u9ad8\u80fd\u5feb\u8282\u594f\u578b', description: '\u51cf\u5c11\u94fa\u57ab\uff0c\u5feb\u901f\u8fdb\u5165\u51b2\u7a81\uff0c\u8fde\u7eed\u63a8\u8fdb\u4e8b\u4ef6' },
  { name: '\u60ac\u7591\u538b\u8feb\u578b', description: '\u8425\u9020\u672a\u77e5\u611f\u3001\u5371\u9669\u611f\u548c\u9010\u6e10\u903c\u8fd1\u7684\u7d27\u5f20\u6c1b\u56f4' },
  { name: '\u6e29\u6696\u6cbb\u6108\u578b', description: '\u805a\u7126\u65e5\u5e38\u5c0f\u4e8b\u3001\u5584\u610f\u3001\u7406\u89e3\u548c\u60c5\u611f\u548c\u89e3' },
  { name: '\u73b0\u5b9e\u624e\u5fc3\u578b', description: '\u5173\u6ce8\u73b0\u5b9e\u56f0\u5883\u3001\u4eba\u60c5\u51b7\u6696\u548c\u751f\u6d3b\u4e2d\u7684\u65e0\u5948' },
  { name: '\u7b2c\u4e00\u4eba\u79f0\u503e\u8bc9\u578b', description: '\u91c7\u7528\u4eb2\u5386\u8005\u53e3\u543b\uff0c\u589e\u5f3a\u4ee3\u5165\u611f\u548c\u771f\u5b9e\u611f' },
  { name: '\u5bf9\u8bdd\u63a8\u52a8\u578b', description: '\u901a\u8fc7\u4eba\u7269\u5bf9\u8bdd\u63a8\u8fdb\u60c5\u8282\uff0c\u51cf\u5c11\u5197\u957f\u53d9\u8ff0' },
  { name: '\u9ed1\u8272\u5e7d\u9ed8\u578b', description: '\u8fd0\u7528\u8352\u8bde\u3001\u8bbd\u523a\u548c\u610f\u5916\u53cd\u5dee\u8868\u8fbe\u6545\u4e8b\u5185\u6838' },
  { name: '\u7535\u5f71\u753b\u9762\u611f', description: '\u901a\u8fc7\u52a8\u4f5c\u3001\u573a\u666f\u548c\u7ec6\u8282\u589e\u5f3a\u753b\u9762\u8868\u73b0\u529b' },
]
const complete = (value?: OptionsResponse) => Boolean(value?.strategy_recommendations.status === 'available' && value.strategy_recommendations.feature_recommendations.length)
const errorDetails = (error: Error): BriefFieldError[] => {
  if (!(error instanceof ApiError) || !error.details || typeof error.details !== 'object') return []
  const fieldErrors = (error.details as { field_errors?: unknown }).field_errors
  return Array.isArray(fieldErrors) ? fieldErrors.filter((item): item is BriefFieldError => Boolean(item && typeof item === 'object' && 'field' in item && 'message' in item)) : []
}
const strategyLabel = (strategy: WritingStrategy | null) => strategies.find(item => item.id === strategy)?.label ?? '未选择'

function RequestError({ error, retry }: { error: Error; retry: () => void }) {
  const status = error instanceof ApiError ? error.status : 0
  return <div className="create-alert" role="alert"><b>!</b><div><strong>{status ? apiStatusMessage(status) : '请求暂时无法完成'}</strong><p>{status >= 500 || status === 0 ? '请检查服务连接后重试。' : error.message}</p></div><button className="create-secondary" onClick={retry}>重试</button></div>
}

function FieldErrors({ errors, prefix }: { errors: BriefFieldError[]; prefix: string }) {
  const visible = errors.filter(item => item.field.startsWith(prefix))
  if (!visible.length) return null
  return <div className="create-field-errors" role="alert">{visible.map((item, index) => <p key={`${item.field}-${index}`}>{item.message}</p>)}</div>
}

export function CreatePage() {
  const navigate = useNavigate()
  const draft = useWritingDraftStore(state => state.draft)
  const updateInputs = useWritingDraftStore(state => state.updateInputs)
  const setRecommendation = useWritingDraftStore(state => state.setRecommendation)
  const setFinalSelection = useWritingDraftStore(state => state.setFinalSelection)
  const setBrief = useWritingDraftStore(state => state.setBrief)
  const setGenerated = useWritingDraftStore(state => state.setGenerated)
  const setWritingStyles = useWritingDraftStore(state => state.setWritingStyles)
  const markGeneratedSaved = useWritingDraftStore(state => state.markGeneratedSaved)
  const [busy, setBusy] = useState<'brief' | 'generate' | 'save' | null>(null)
  const [error, setError] = useState<Error | null>(null)
  const [briefErrors, setBriefErrors] = useState<BriefFieldError[]>([])
  const [savedWork, setSavedWork] = useState<SavedWork | null>(null)
  useEffect(() => { setSavedWork(null) }, [draft.channel, draft.genre, draft.unifiedSubcategoryId, draft.strategy])

  const categories = useQuery({
    queryKey: ['writing-categories', draft.channel],
    queryFn: ({ signal }) => creationApi.categories(draft.channel!, undefined, signal),
    enabled: Boolean(draft.channel), retry: false,
  })
  const selectedCategory = categories.data?.items.find(item => item.genre === draft.genre && item.unified_subcategory_id === draft.unifiedSubcategoryId)
  const optionQuery = useQuery({
    queryKey: ['mapped-writing-options', draft.channel, draft.genre, draft.unifiedSubcategoryId, draft.mappingVersion, draft.strategy],
    queryFn: ({ signal }) => {
      if (!draft.channel || !draft.genre || !draft.unifiedSubcategoryId || !draft.mappingVersion || !draft.strategy) throw new Error('请先选择完整的创作方向和策略。')
      return creationApi.options({ channel: draft.channel, genre: draft.genre, unified_subcategory_id: draft.unifiedSubcategoryId, mapping_version: draft.mappingVersion, strategy: draft.strategy, test_mode: false }, signal)
    },
    enabled: Boolean(draft.channel === 'male' && selectedCategory && draft.strategy), retry: false,
  })
  const currentOptions = optionQuery.data
  useEffect(() => {
    if (currentOptions && complete(currentOptions) && draft.recommendation !== currentOptions) setRecommendation(currentOptions)
  }, [currentOptions, draft.recommendation, setRecommendation])

  const finalSelection = draft.finalSelection
  const tierGroups = useMemo(() => {
    const roots = new Map<string, { name: string; categories: Map<string, { id: string; name: string; items: OptionFeature[] }> }>()
    for (const item of draft.recommendation?.features ?? []) {
      const rootName = item.tier1_name || item.dimension || 'Other'
      const categoryId = item.tier2_id || `legacy:${item.dimension}`
      const categoryName = item.tier2_name || item.dimension || 'Unclassified'
      if (!roots.has(rootName)) roots.set(rootName, { name: rootName, categories: new Map() })
      const root = roots.get(rootName)!
      if (!root.categories.has(categoryId)) root.categories.set(categoryId, { id: categoryId, name: categoryName, items: [] })
      root.categories.get(categoryId)!.items.push(item)
    }
    return [...roots.values()].map(root => ({ ...root, categories: [...root.categories.values()] }))
  }, [draft.recommendation])
  const hasMoreTagCandidates = Boolean(draft.recommendation && draft.recommendation.strategy_recommendations.tag_recommendations.length > 5)
  const limitedFeatureDefaults = Boolean(draft.recommendation && draft.recommendation.strategy_recommendations.feature_recommendations.length > 6)

  function clearErrors() { setBriefErrors([]); setError(null) }
  function chooseChannel(channel: 'male' | 'female') {
    clearErrors()
    updateInputs({ channel, genre: '', unifiedSubcategoryId: '', mappingVersion: '', strategy: null })
  }
  function chooseGenre(genre: string) {
    const item = categories.data?.items.find(category => category.genre === genre)
    clearErrors()
    updateInputs({ genre, unifiedSubcategoryId: '', mappingVersion: item?.mapping_version ?? categories.data?.mapping_version ?? '' })
  }
  function chooseCategory(id: string) {
    const item = categories.data?.items.find(category => category.unified_subcategory_id === id)
    clearErrors()
    updateInputs({ unifiedSubcategoryId: id, mappingVersion: item?.mapping_version ?? '' })
  }
  function chooseStrategy(strategy: WritingStrategy) {
    clearErrors()
    updateInputs({ strategy })
  }
  function toggleTag(platform: string, tag: string) {
    if (!finalSelection) return
    clearErrors()
    const exists = finalSelection.platform_original_tags.some(item => item.platform === platform && item.tag === tag)
    if (!exists && finalSelection.platform_original_tags.length >= MAX_TAGS) return
    setFinalSelection({ ...finalSelection, platform_original_tags: exists ? finalSelection.platform_original_tags.filter(item => !(item.platform === platform && item.tag === tag)) : [...finalSelection.platform_original_tags, { platform, tag }] })
  }
  function toggleTier2(items: OptionFeature[]) {
    if (!finalSelection) return
    const recommended = draft.recommendation?.strategy_recommendations.feature_recommendations ?? []
    const ids = new Set(items.map(item => `${item.feature_namespace}:${item.feature_id}`))
    const currentlySelected = finalSelection.selected_features.some(x => ids.has(`${x.feature_namespace}:${x.feature_id}`))
    const selected_features = currentlySelected
      ? finalSelection.selected_features.filter(x => !ids.has(`${x.feature_namespace}:${x.feature_id}`))
      : [...finalSelection.selected_features, ...recommended.filter(x => items.some(item => item.feature_namespace === x.feature_namespace && item.feature_id === x.feature_id) && !finalSelection.selected_features.some(y => y.feature_namespace === x.feature_namespace && y.feature_id === x.feature_id)).slice(0, Math.max(0, MAX_FEATURES - finalSelection.selected_features.length)).map(x => ({ feature_namespace: x.feature_namespace, feature_id: x.feature_id, name: x.feature_name, dimension: x.dimension, tier1_name: x.tier1_name, tier2_id: x.tier2_id, tier2_name: x.tier2_name, source_dictionary: x.source_dictionary, authorization_source: x.authorization_source }))]
    setFinalSelection({ ...finalSelection, selected_features, selected_dimensions: [...new Set(selected_features.map(x => x.dimension).filter((x): x is string => Boolean(x)))] })
  }
  function toggleFeature(item: NonNullable<typeof draft.recommendation>['features'][number]) {
    if (!finalSelection) return
    clearErrors()
    const exists = finalSelection.selected_features.some(x => x.feature_namespace === item.feature_namespace && x.feature_id === item.feature_id)
    if (!exists && finalSelection.selected_features.length >= MAX_FEATURES) return
    const selected_features = exists ? finalSelection.selected_features.filter(x => !(x.feature_namespace === item.feature_namespace && x.feature_id === item.feature_id)) : [...finalSelection.selected_features, { feature_namespace: item.feature_namespace, feature_id: item.feature_id, name: item.feature_name, dimension: item.dimension, tier1_name: item.tier1_name, tier2_id: item.tier2_id, tier2_name: item.tier2_name, source_dictionary: item.source_dictionary, authorization_source: item.authorization_source }]
    setFinalSelection({ ...finalSelection, selected_features, selected_dimensions: [...new Set(selected_features.map(x => x.dimension).filter((x): x is string => Boolean(x)))] })
  }
  async function confirmBrief() {
    if (!draft.channel || draft.channel !== 'male') {
      setBriefErrors([{ field: 'creation_context.channel', code: 'channel_unavailable', message: '请选择已开放创作的男频频道。' }])
      return
    }
    if (!draft.genre || !draft.unifiedSubcategoryId || !selectedCategory) {
      setBriefErrors([{ field: 'creation_context.unified_subcategory_id', code: 'missing_direction', message: '请先选择题材和统一细分类。' }])
      return
    }
    if (!draft.strategy) {
      setBriefErrors([{ field: 'creation_context.strategy', code: 'missing_strategy', message: '请选择创作策略。' }])
      return
    }
    if (!draft.recommendation || !finalSelection) {
      setBriefErrors([{ field: 'final_selection', code: 'missing_selection', message: '请等待当前方向的推荐素材加载完成。' }])
      return
    }
    setBusy('brief'); setError(null); setBriefErrors([])
    try {
      const brief = await creationApi.brief({
        creation_context: { channel: draft.channel, genre: draft.genre, original_category: '', original_category_platform: '', unified_subcategory_id: draft.unifiedSubcategoryId, display_name: selectedCategory.display_name, mapping_version: draft.mappingVersion, source_categories: draft.recommendation.source_categories, strategy: draft.strategy, target_length: draft.targetLength, selected_dimensions: finalSelection.selected_dimensions ?? [], test_mode: false },
        recommendation_snapshot: draft.recommendation.recommendation_snapshot,
        final_selection: { platform_original_tags: finalSelection.platform_original_tags, selected_features: finalSelection.selected_features, selected_dimensions: finalSelection.selected_dimensions ?? [] },
        user_prompt: draft.requirements,
      })
      setBrief(brief)
    } catch (cause) {
      const next = cause instanceof Error ? cause : new Error('无法整理创作方案。')
      const fields = errorDetails(next)
      if (fields.length) setBriefErrors(fields)
      else setError(next)
    } finally { setBusy(null) }
  }
  async function generate() {
    if (!draft.frozenBrief) return
    setBusy('generate'); setError(null)
    try {
      const result = await creationApi.generate({ creation_context: draft.frozenBrief.creation_context, recommendation_snapshot: draft.frozenBrief.recommendation_snapshot, final_selection: draft.frozenBrief.final_selection, user_prompt: draft.frozenBrief.user_prompt, writing_styles: draft.writingStyles })
      setSavedWork(null)
      setGenerated({ text: result.result.text, model: result.result.model, quality_checks: result.result.quality_checks, configuration: { ...result.configuration, creation_context: draft.frozenBrief.creation_context, recommendation_snapshot: draft.frozenBrief.recommendation_snapshot, final_selection: draft.frozenBrief.final_selection, writing_styles: draft.writingStyles, quality_checks: result.result.quality_checks, target_length: draft.frozenBrief.creation_context.target_length } })
      navigate('/user/works/read', { state: { generated: { text: result.result.text, model: result.result.model, configuration: { ...result.configuration, creation_context: draft.frozenBrief.creation_context, recommendation_snapshot: draft.frozenBrief.recommendation_snapshot, final_selection: draft.frozenBrief.final_selection, target_length: draft.frozenBrief.creation_context.target_length }, title: selectedCategory?.display_name ?? '未命名短篇', genre: draft.genre, strategy: draft.strategy }, saved: false } })
    } catch (cause) { setError(cause instanceof Error ? cause : new Error('故事生成失败。')) } finally { setBusy(null) }
  }
  async function save() {
    if (!draft.generated || !draft.frozenBrief || !draft.strategy) return
    setBusy('save'); setError(null)
    try {
      const work = await creationApi.save({ title: selectedCategory?.display_name ?? '未命名短篇', body: draft.generated.text, channel: 'male', genre: draft.genre, strategy: draft.strategy, configuration: draft.generated.configuration, model_name: draft.generated.model })
      setSavedWork(work)
      markGeneratedSaved(work.work_id)
      navigate(`/user/works/${work.work_id}/read`, { replace: true })
    } catch (cause) { setError(cause instanceof Error ? cause : new Error('保存或读取失败。')) } finally { setBusy(null) }
  }
  const jumpToMaterials = () => document.getElementById('creation-materials')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  const selectedFeaturePaths = (finalSelection?.selected_features ?? []).map(feature => { const item=draft.recommendation?.features.find(x => x.feature_namespace===feature.feature_namespace && x.feature_id===feature.feature_id); return [item?.tier1_name || feature.dimension, item?.tier2_name, feature.name || item?.feature_name || feature.feature_id].filter(Boolean).join(' / ') })

  return <div className="create-page">
    <header className="create-hero"><div><span className="create-eyebrow">NOVELSCOPE · 创作工作台</span><h1>从一个故事方向<br/><em>开始你的创作</em></h1><p>选择题材和创作方式，查看系统推荐素材，再整理成可确认的故事方案。</p></div><div className="create-hero-art" aria-hidden="true"><div className="create-book">N</div></div></header>

    <section className="create-section"><div className="create-step-heading"><span>01</span><div><h2>选择创作频道</h2><p>第一版开放男频创作。女频分类可查看，创作功能暂未开放。</p></div></div><div className="channel-cards">
      <button className={`channel-card ${draft.channel === 'male' ? 'active' : ''}`} aria-pressed={draft.channel === 'male'} onClick={() => chooseChannel('male')}><span className="channel-symbol">男</span><span><strong>男频</strong><small>创作功能已开放</small></span><i aria-hidden="true">{draft.channel === 'male' ? '✓' : ''}</i></button>
      <button className={`channel-card ${draft.channel === 'female' ? 'active' : ''}`} aria-pressed={draft.channel === 'female'} title="女频创作暂未开放，可查看分类" onClick={() => chooseChannel('female')}><span className="channel-symbol">女</span><span><strong>女频</strong><small>创作暂未开放，可查看分类配置</small></span><i aria-hidden="true">{draft.channel === 'female' ? '✓' : ''}</i></button>
    </div></section>
    {draft.channel === 'female' && <div className="create-alert create-alert-warning" role="status"><b>i</b><div><strong>女频创作暂未开放</strong><p>女频分类数据仍保留在市场分析和数据管理中。</p></div></div>}

    <section className="create-section" id="creation-direction"><div className="create-step-heading"><span>02</span><div><h2>选择题材</h2><p>从当前频道的分类配置中选择一个一级题材。</p></div></div>
      {!draft.channel && <p className="create-hint">请先选择创作频道，题材选项会在这里显示。</p>}
      {categories.isLoading && <p className="create-hint">正在读取题材配置…</p>}
      {categories.error && <RequestError error={categories.error} retry={() => void categories.refetch()} />}
      {categories.data && draft.channel && <div className="choice-grid genre-grid" role="group" aria-label="题材大类">{categories.data.genres.map(genre => <button key={genre} type="button" className={`choice-card ${draft.genre === genre ? 'active' : ''}`} aria-pressed={draft.genre === genre} onClick={() => chooseGenre(genre)}><span>{genre}</span><i aria-hidden="true">{draft.genre === genre ? '✓' : ''}</i></button>)}</div>}
      <FieldErrors errors={briefErrors.filter(item => item.field.startsWith('creation_context') && !item.field.startsWith('creation_context.strategy'))} prefix="creation_context" />
    </section>

    {draft.channel && draft.genre && <section className="create-section"><div className="create-step-heading"><span>03</span><div><h2>选择统一细分类</h2><p>分类名称跨平台统一展示，来源平台由系统在授权时解析。</p></div></div>
      {categories.data && <div className="choice-grid category-grid" role="group" aria-label="统一细分类">{categories.data.items.filter(item => item.genre === draft.genre).map(item => <button key={item.unified_subcategory_id} type="button" className={`choice-card category-choice ${draft.unifiedSubcategoryId === item.unified_subcategory_id ? 'active' : ''}`} aria-pressed={draft.unifiedSubcategoryId === item.unified_subcategory_id} onClick={() => chooseCategory(item.unified_subcategory_id)}><span>{item.display_name}</span><i aria-hidden="true">{draft.unifiedSubcategoryId === item.unified_subcategory_id ? '✓' : ''}</i></button>)}</div>}
      <FieldErrors errors={briefErrors} prefix="creation_context" />
    </section>}

    <section className="create-section"><div className="create-step-heading"><span>04</span><div><h2>选择创作策略</h2><p>策略卡片始终可见。选定策略和完整方向后，系统才会请求本方向的推荐。</p></div></div>
      <div className="strategy-cards" role="group" aria-label="创作策略">{strategies.map(strategy => {
        const chosen = draft.strategy === strategy.id
        const available = currentOptions?.strategy_recommendations.status === 'available' && currentOptions.strategy_recommendations.feature_recommendations.length > 0
        const unavailableReason = currentOptions?.strategy_recommendations.message || '当前方向暂时无法同时推荐两类素材。'
        return <button key={strategy.id} type="button" className={`strategy-card ${chosen ? 'active' : ''}`} aria-pressed={chosen} disabled={draft.channel === 'female'} onClick={() => chooseStrategy(strategy.id)}><strong>{strategy.label}</strong><span>{strategyDescriptions[strategy.id]}</span><small>{draft.channel === 'female' ? '女频创作暂未开放' : chosen && optionQuery.isLoading ? '正在查询此策略的推荐…' : chosen && currentOptions ? available ? `当前方向可用 · ${currentOptions.sample_size.toLocaleString()} 部作品` : `暂不可用 · ${unavailableReason}` : chosen && optionQuery.error ? '查询失败，请在下方重试' : !draft.channel ? '选择男频后可使用' : '选择此策略后查询推荐'}</small></button>
      })}</div>
      {draft.strategy && optionQuery.error && <RequestError error={optionQuery.error} retry={() => void optionQuery.refetch()} />}
      {draft.strategy && currentOptions && !complete(currentOptions) && <div className="create-alert create-alert-warning" role="status"><b>i</b><div><strong>此策略暂不可用</strong><p>{currentOptions.strategy_recommendations.message || '当前方向未达到完整素材推荐要求，请更换策略。'}</p></div></div>}
      <FieldErrors errors={briefErrors} prefix="creation_context.strategy" />
    </section>

    {draft.channel === 'male' && optionQuery.isLoading && <section className="create-section"><p className="create-hint">正在根据所选方向和策略准备素材推荐…</p></section>}
    {draft.channel === 'male' && currentOptions && complete(currentOptions) && draft.recommendation && <>
      <section className="create-section" id="creation-materials"><div className="create-step-heading"><span>05</span><div><h2>调整推荐素材</h2><p>默认选中推荐素材，你可以增删。平台来源只用于后台身份校验。</p></div></div>
        <p className="create-hint">当前样本 {draft.recommendation.sample_size.toLocaleString()} 部 · {draft.recommendation.display_name} · 小标签 {finalSelection?.platform_original_tags.length ?? 0}/{MAX_TAGS} · 内容特征 {finalSelection?.selected_features.length ?? 0}/{MAX_FEATURES}</p>
        {(hasMoreTagCandidates || limitedFeatureDefaults) && <p className="selection-limit-note" role="status">系统默认选中排序靠前的 5 个小标签；你还可以从更多候选中选择，最终最多保留 {MAX_TAGS} 个。内容特征推荐规则保持不变。</p>}
        <FieldErrors errors={briefErrors} prefix="final_selection.platform_original_tags" />
        <h3>平台原始小标签 <span>{finalSelection?.platform_original_tags.length ?? 0}/{MAX_TAGS}</span></h3><h4>系统推荐</h4><div className="material-options">{draft.recommendation.strategy_recommendations.tag_recommendations.slice(0, 5).map(item => {
          const checked = Boolean(finalSelection?.platform_original_tags.some(x => x.platform === item.platform && x.tag === item.name))
          return <label key={`${item.platform}:${item.name}`}><input type="checkbox" checked={checked} disabled={!checked && (finalSelection?.platform_original_tags.length ?? 0) >= MAX_TAGS} onChange={() => toggleTag(item.platform, item.name)} /><span>{item.name}</span><small>{item.work_count} 部</small></label>
        })}</div>{hasMoreTagCandidates && <details className="more-material-options"><summary>更多可选标签（{draft.recommendation.strategy_recommendations.tag_recommendations.length - 5}）</summary><div className="material-options">{draft.recommendation.strategy_recommendations.tag_recommendations.slice(5).map(item => {
          const checked = Boolean(finalSelection?.platform_original_tags.some(x => x.platform === item.platform && x.tag === item.name))
          return <label key={`${item.platform}:${item.name}`}><input type="checkbox" checked={checked} disabled={!checked && (finalSelection?.platform_original_tags.length ?? 0) >= MAX_TAGS} onChange={() => toggleTag(item.platform, item.name)} /><span>{item.name}</span><small>{item.work_count} 部</small></label>
        })}</div></details>}
        <FieldErrors errors={briefErrors} prefix="final_selection.selected_features" />
        <h3>Content features <span>{finalSelection?.selected_features.length ?? 0}/{MAX_FEATURES}</span></h3>{tierGroups.map(root => <fieldset className="feature-dimension" key={root.name}><legend>{root.name}</legend>{root.categories.map(category => {
          const recommended = draft.recommendation!.strategy_recommendations.feature_recommendations.filter(x => category.items.some(item => item.feature_namespace === x.feature_namespace && item.feature_id === x.feature_id))
          const categorySelected = category.items.some(item => finalSelection?.selected_features.some(x => x.feature_namespace === item.feature_namespace && x.feature_id === item.feature_id))
          return <details className="feature-tier2" key={category.id} open={recommended.length > 0}><summary><input aria-label={category.name} type="checkbox" checked={categorySelected} disabled={!recommended.length && !categorySelected} onChange={() => toggleTier2(category.items)} /><strong>{category.name}</strong><small>{recommended.length ? 'Recommended direction' : 'Expand'}</small></summary><div className="material-options">{category.items.map(item => {
            const checked = Boolean(finalSelection?.selected_features.some(x => x.feature_namespace === item.feature_namespace && x.feature_id === item.feature_id))
            const rec = recommended.find(x => x.feature_namespace === item.feature_namespace && x.feature_id === item.feature_id)
            const count = item.support_count ?? item.work_count ?? 0
            return <label key={`${item.feature_namespace}:${item.feature_id}`}><input type="checkbox" checked={checked} disabled={!checked && (finalSelection?.selected_features.length ?? 0) >= MAX_FEATURES} onChange={() => toggleFeature(item)} /><span>{item.feature_name}{count < 3 && <small className="small-sample-hint">Small sample</small>}{rec?.recommendation_reason && <small className="recommendation-reason">{rec.recommendation_reason}</small>}</span><small>{count} works</small></label>
          })}</div></details>
        })}</fieldset>)}
      </section>
      <section className="create-section create-draft-section"><div className="creation-material-preview"><strong>{'\u672c\u6b21 AI \u5c06\u6309\u4ee5\u4e0b\u7d20\u6750\u521b\u4f5c'}</strong><p>{draft.strategy ? strategyDescriptions[draft.strategy] : ''}</p><h4>{'\u5e73\u53f0\u539f\u59cb\u5c0f\u6807\u7b7e'}</h4><ul>{(finalSelection?.platform_original_tags ?? []).map(item => <li key={`${item.platform}:${item.tag}`}>{item.platform} &middot; {item.tag}</li>)}</ul><h4>{'\u6807\u51c6\u5185\u5bb9\u7279\u5f81\uff08\u4e00\u7ea7 \u2192 \u4e8c\u7ea7 \u2192 \u4e09\u7ea7\uff09'}</h4><ul>{(finalSelection?.selected_features ?? []).map(feature => { const item=draft.recommendation?.features.find(x => x.feature_namespace===feature.feature_namespace && x.feature_id===feature.feature_id); return <li key={`${feature.feature_namespace}:${feature.feature_id}`}>{item?.tier1_name || feature.dimension || ''} &rarr; {item?.tier2_name || ''} &rarr; {feature.name || item?.feature_name || feature.feature_id}</li> })}</ul></div><section className="writing-style-section" aria-labelledby="writing-style-title"><div className="writing-style-heading"><div><h3 id="writing-style-title">{ '\u5199\u4f5c\u98ce\u683c' } <span>{draft.writingStyles.length}/3</span></h3><p>{'\u72ec\u7acb\u63a7\u5236\u8868\u8fbe\u65b9\u5f0f\uff0c\u4e0d\u6539\u53d8\u63a8\u8350\u7d20\u6750\u548c\u5185\u5bb9\u7279\u5f81\u3002'}</p></div><button type="button" className="create-secondary" disabled={!draft.writingStyles.length} onClick={() => setWritingStyles([])}>{'\u6e05\u7a7a\u9009\u62e9'}</button></div><div className="writing-style-options" role="group" aria-label={'\u5199\u4f5c\u98ce\u683c\uff0c\u53ef\u9009\u6700\u591a\u4e09\u79cd'}>{WRITING_STYLE_OPTIONS.map(style => { const chosen=draft.writingStyles.includes(style.name); const blocked=!chosen && draft.writingStyles.length>=3; return <button type="button" key={style.name} className={`writing-style-option ${chosen ? 'active' : ''}`} aria-pressed={chosen} aria-disabled={blocked} title={blocked ? '\u6700\u591a\u9009\u62e93\u79cd\u5199\u4f5c\u98ce\u683c' : undefined} onClick={() => { if (chosen) setWritingStyles(draft.writingStyles.filter(x => x !== style.name)); else if (!blocked) setWritingStyles([...draft.writingStyles, style.name]) }}><strong>{style.name}</strong><small>{style.description}</small></button> })}</div>{draft.writingStyles.length>=3 && <p className="writing-style-limit" role="status">{'\u5df2\u8fbe\u5230\u4e0a\u9650\uff0c\u6700\u591a\u9009\u62e93\u79cd\uff1b\u53d6\u6d88\u4e00\u4e2a\u540e\u53ef\u7ee7\u7eed\u9009\u62e9\u3002'}</p>}</section>
      <div className="create-step-heading"><span>06</span><div><h2>补充创作要求</h2><p>写下人物设定、故事背景、剧情方向或语言风格。</p></div></div><textarea className="requirements-input" maxLength={4000} value={draft.requirements} onChange={event => { clearErrors(); updateInputs({ requirements: event.target.value }) }} placeholder="写下故事背景、人物关系、氛围、情节要求或其他限制…"/><div className="input-footer"><span>用于本次创作</span><span>{draft.requirements.length} / 4000</span></div><label className="length-field">目标篇幅<select value={draft.targetLength} onChange={event => { clearErrors(); updateInputs({ targetLength: Number(event.target.value) }) }}>{[300, 500, 800, 1000, 1500, 2000, 3000, 5000].map(value => <option key={value} value={value}>{value.toLocaleString()} 字</option>)}</select><small>300–5,000 字，默认 1,500</small></label></section>
      <section className="create-section"><div className="create-step-heading"><span>07</span><div><h2>整理故事创作方案</h2><p>系统将根据你选择的创作方向、素材和补充要求，整理成一份故事创作方案，确认后即可开始生成。</p></div></div><div className="direction-action"><button className="create-primary" disabled={busy !== null || optionQuery.isLoading} onClick={() => void confirmBrief()}>{busy === 'brief' ? '正在整理方案…' : '整理故事创作方案'}</button></div>
        {briefErrors.length > 0 && <div className="create-field-errors create-field-errors-summary" role="alert"><strong>请按以下提示调整：</strong>{briefErrors.map((item, index) => <p key={`${item.field}-${index}`}><span>{item.field.startsWith('final_selection.platform_original_tags') ? '推荐素材' : item.field.startsWith('final_selection.selected_features') ? '推荐素材' : item.field.startsWith('creation_context.strategy') ? '创作策略' : item.field.includes('mapping_version') || item.field.startsWith('creation_context') ? '创作方向' : '创作方案'}：</span>{item.message}</p>)}</div>}
        {error && <RequestError error={error} retry={() => { setError(null); void confirmBrief() }} />}
      </section>
      {draft.frozenBrief && <section className="create-section story-plan" aria-label="故事创作方案"><div className="create-step-heading"><span>08</span><div><h2>故事创作方案</h2><p>请检查方案内容。修改方向或素材后，需要重新整理方案。</p></div></div>
        <dl className="story-plan-grid"><div><dt>频道</dt><dd>男频</dd></div><div><dt>题材</dt><dd>{draft.frozenBrief.creation_context.genre} · {draft.frozenBrief.creation_context.display_name}</dd></div><div><dt>创作策略</dt><dd>{strategyLabel(draft.frozenBrief.creation_context.strategy)}</dd></div><div><dt>{'\u5199\u4f5c\u98ce\u683c'}</dt><dd>{draft.writingStyles.join('\u3001') || '\u81ea\u7136\u77ed\u7bc7\u53d9\u4e8b\uff08\u672a\u9009\u62e9\u98ce\u683c\uff09'}</dd></div><div><dt>目标篇幅</dt><dd>{draft.frozenBrief.creation_context.target_length.toLocaleString()} 字</dd></div><div><dt>小标签</dt><dd>{draft.frozenBrief.final_selection.platform_original_tags.map(item => item.tag).join('、') || '未选择'}</dd></div><div><dt>标准内容特征</dt><dd>{selectedFeaturePaths.join('、') || '未选择'}</dd></div><div className="wide"><dt>补充要求</dt><dd>{draft.frozenBrief.user_prompt || '无'}</dd></div></dl>
        <p className="create-hint">已检查当前方向下的素材授权 · 样本 {draft.frozenBrief.validation.sample_size.toLocaleString()} 部</p><div className="direction-action"><button className="create-secondary" onClick={jumpToMaterials}>返回修改素材</button><button className="create-primary" disabled={busy !== null} onClick={() => void generate()}>{busy === 'generate' ? '正在生成故事…' : '开始生成故事'}</button></div>
        {error && <RequestError error={error} retry={() => { setError(null); void generate() }} />}
      </section>}
      {draft.generated && <section className="create-section"><div className="create-step-heading"><span>09</span><div><h2>保存并阅读故事</h2><p>保存后会重新读取作品供你核对。</p></div></div><textarea className="requirements-input" readOnly value={draft.generated.text}/>{draft.generated.quality_checks && <details className="generation-quality"><summary>{'\u751f\u6210\u7ed3\u679c\u68c0\u67e5'}</summary><p>{'\u7bc7\u5e45' }：{draft.generated.quality_checks.length.actual_non_whitespace}/{draft.generated.quality_checks.length.target} {'\u5b57' } ({draft.generated.quality_checks.length.within_target_band ? 'within range' : 'outside range'}) &middot; {'\u7279\u5f81\u5b57\u9762\u8986\u76d6' }：{draft.generated.quality_checks.feature_literal_coverage == null ? 'N/A' : `${Math.round(draft.generated.quality_checks.feature_literal_coverage * 100)}%`} &middot; {'\u53c2\u8003\u6587\u672c\u76f8\u4f3c\u6027' }：{Math.round(draft.generated.quality_checks.reference_overlap.max_overlap * 100)}% ({draft.generated.quality_checks.reference_overlap.reference_count} {'\u7bc7\u53c2\u8003'})</p>{draft.generated.quality_checks.possible_mechanical_stacking && <p>{'\u53ef\u80fd\u5b58\u5728\u7279\u5f81\u5806\u53e0\uff0c\u5efa\u8bae\u4eba\u5de5\u9605\u8bfb\u590d\u6838'}</p>}<p>{'\u8fd9\u4e9b\u662f\u89c4\u5219\u63d0\u793a\uff0c\u4e0d\u4ee3\u66ff\u4eba\u5de5\u8bc4\u9605\uff1b\u76f8\u4f3c\u6027\u4ec5\u68c0\u67e5\u5df2\u9009\u7279\u5f81\u7684\u53c2\u8003\u4f5c\u54c1\u6837\u672c'}</p></details>}<button className="create-primary" disabled={busy !== null} onClick={() => void save()}>{busy === 'save' ? '正在保存…' : '保存故事'}</button>{savedWork && <><div className="create-alert" role="status"><b>✓</b><div><strong>故事已保存并重新读取</strong><p>{savedWork.title} · ID {savedWork.work_id}</p></div></div><h3>保存后读取的故事</h3><textarea className="requirements-input" readOnly value={savedWork.body}/></>}</section>}
    </>}
  </div>
}
