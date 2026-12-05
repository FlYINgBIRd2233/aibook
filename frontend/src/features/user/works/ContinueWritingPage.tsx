import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { creationApi } from '../create/creationApi'
import { useWritingDraftStore } from '../../../stores/writingDraftStore'

export function ContinueWritingPage() {
  const MAX_CONTEXT = 2800
  const MAX_REQUIREMENTS = 1000
  const { workId } = useParams()
  const navigate = useNavigate()
  const setGenerated = useWritingDraftStore(state => state.setGenerated)
  const [requirements, setRequirements] = useState('')
  const [continuationContext, setContinuationContext] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const id = Number(workId)
  const source = useQuery({ queryKey: ['writing-work', id], queryFn: ({ signal }) => creationApi.read(id, signal), enabled: Number.isSafeInteger(id) && id > 0, retry: false })
  const context = (source.data?.configuration.creation_context ?? source.data?.configuration) as { channel?: 'male' | 'female'; genre?: string; display_name?: string; strategy?: string } | undefined
  const selection = source.data?.configuration.final_selection as { platform_original_tags?: Array<{ platform?: string; tag?: string }>; selected_features?: Array<{ name?: string; feature_name?: string; feature_id?: string; dimension?: string }> } | undefined
  const contextText = continuationContext ?? source.data?.body ?? ''
  const contextTooLong = contextText.length > MAX_CONTEXT
  const promptTooLong = contextText.length + requirements.length + 120 > 4000

  async function continueStory() {
    if (!source.data || contextTooLong || promptTooLong || requirements.length > MAX_REQUIREMENTS) return
    setBusy(true); setError(null)
    try {
      const result = await creationApi.continueGenerate(source.data.configuration, contextText, requirements)
      const generated = { text: result.result.text, model: result.result.model, configuration: result.configuration, title: `${source.data.title}（续写）`, genre: context?.genre ?? source.data.genre, strategy: context?.strategy ?? source.data.strategy }
      setGenerated({ text: generated.text, model: generated.model, configuration: generated.configuration })
      navigate('/user/works/read', { state: { generated } })
    } catch (cause) { setError(cause instanceof Error ? cause.message : '续写生成失败，原作品未发生修改。') }
    finally { setBusy(false) }
  }

  return <section className="continue-writing-page">
    <header className="page-heading"><div><span className="create-eyebrow">NOVELSCOPE · CONTINUE</span><h1 className="reader-headline">基于已保存作品继续创作</h1><p>续写会生成一份新的临时内容。保存后会创建新的作品 ID，原作品保持不变。</p></div><Link className="reader-link" to={source.data ? `/user/works/${source.data.work_id}/read` : '/user/works'}>返回原作品</Link></header>
    {source.isLoading && <p className="create-hint">正在读取原作品及其创作配置…</p>}
    {source.error && <div className="create-alert create-alert-warning" role="alert"><b>!</b><div><strong>无法读取原作品</strong><p>{source.error.message}</p></div><button className="create-secondary" onClick={() => void source.refetch()}>重试</button></div>}
    {source.data && <>
      <article className="work-card continue-source"><h2>{source.data.title}</h2><p>原作品 ID {source.data.work_id} · {context?.channel === 'female' ? '女频' : '男频'} · {context?.genre ?? source.data.genre} · {context?.display_name ?? source.data.original_category} · {context?.strategy ?? source.data.strategy}</p>
        <details><summary>查看原作品正文</summary><div className="continue-source-body">{source.data.body}</div></details>
        <details><summary>本次续写沿用的创作配置</summary><p>平台标签：{selection?.platform_original_tags?.map(item => `${item.platform ?? ''}:${item.tag ?? ''}`).join('、') || '未记录'}</p><p>标准特征：{selection?.selected_features?.map(item => item.name ?? item.feature_name ?? item.feature_id ?? '').join('、') || '未记录'}</p><p>目标篇幅：{String(source.data.configuration.target_length ?? '未记录')}</p></details>
      </article>
      <section className="create-section continue-requirements"><h2>续写上下文与要求</h2><p>原文上下文上限为 {MAX_CONTEXT.toLocaleString()} 字符，续写要求上限为 {MAX_REQUIREMENTS.toLocaleString()} 字符，以适配现有 Generate API 的提示长度限制。超长原文需要你手动选取关键内容，不会自动截断。</p>
        <label>用于续写的原文上下文<textarea className="requirements-input" rows={10} value={contextText} onChange={event => setContinuationContext(event.target.value)} /></label><p className={`continue-count ${contextTooLong ? 'continue-count-error' : ''}`}>{contextText.length} / {MAX_CONTEXT} 字符{contextTooLong ? ' · 请手动缩短并保留关键情节' : ''}</p>
        <label>本次续写要求<textarea className="requirements-input" maxLength={MAX_REQUIREMENTS} rows={5} value={requirements} onChange={event => setRequirements(event.target.value)} placeholder="例如：延续原有叙事风格，让主角与对手暂时合作，并在本段结尾留下新的悬念。" /></label><p className={`continue-count ${promptTooLong || requirements.length > MAX_REQUIREMENTS ? 'continue-count-error' : ''}`}>{requirements.length} / {MAX_REQUIREMENTS} 字符{promptTooLong ? ' · 与上下文合计超出接口限制' : ''}</p>
        {error && <div className="create-alert create-alert-warning" role="alert"><b>!</b><div><strong>续写没有完成</strong><p>{error} 原作品仍未修改。</p></div></div>}
        <button className="create-primary" disabled={busy || contextTooLong || promptTooLong || requirements.length > MAX_REQUIREMENTS} onClick={() => void continueStory()}>{busy ? '正在按原配置生成续写…' : '生成续写'}</button>
      </section>
    </>}
  </section>
}
