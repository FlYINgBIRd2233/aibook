import { useEffect, useMemo, useState } from 'react'
import { Link, useBlocker, useLocation, useNavigate, useParams } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { creationApi, type SavedWork } from '../create/creationApi'
import { ApiError } from '../../../shared/api/client'
import { useWritingDraftStore } from '../../../stores/writingDraftStore'

type GeneratedStory = { text: string; model: string; configuration: Record<string, unknown>; title: string; genre: string; strategy: string }
type ReaderState = { generated?: GeneratedStory; saved?: boolean }
const strategyLabel = (value?: string) => ({ heat: '热度优先', robust: '稳健优先', innovation: '创新优先', explore: '新趋势探索' }[value ?? ''] ?? '创作方向信息暂不可用')
const isChapterHeading = (line: string) => /^第[0-9一二三四五六七八九十百千零〇两]+[章节回卷幕集].{0,60}$/.test(line.trim())
const countWords = (text: string) => [...text].filter(char => !/\s/.test(char)).length

export function ReaderPage() {
  const { workId } = useParams()
  const location = useLocation()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const routeState = location.state as ReaderState | null
  const draftGenerated = useWritingDraftStore(state => state.draft.generated)
  const markGeneratedSaved = useWritingDraftStore(state => state.markGeneratedSaved)
  const setDraftGenerated = useWritingDraftStore(state => state.setGenerated)
  const draftContext = draftGenerated?.configuration.creation_context as { genre?: string; strategy?: string; display_name?: string } | undefined
  const generated: GeneratedStory | undefined = routeState?.generated ?? (draftGenerated ? { ...draftGenerated, title: draftContext?.display_name ?? '本次生成内容', genre: draftContext?.genre ?? '', strategy: draftContext?.strategy ?? '' } : undefined)
  const [work, setWork] = useState<SavedWork | null>(null)
  const [loading, setLoading] = useState(Boolean(workId))
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [editing, setEditing] = useState(false)
  const [editTitle, setEditTitle] = useState('')
  const [editBody, setEditBody] = useState('')
  const [fontSize, setFontSize] = useState(18)
  const [lineHeight, setLineHeight] = useState(1.9)
  const [warm, setWarm] = useState(true)
  const isPersisted = Boolean(workId && work)
  const isDirty = Boolean(editing && work && (editTitle !== work.title || editBody !== work.body))
  const blocker = useBlocker(isDirty)

  useEffect(() => {
    if (!workId) { setLoading(false); return }
    const id = Number(workId)
    if (!Number.isSafeInteger(id) || id <= 0) { setError('作品 ID 无效。'); setLoading(false); return }
    const controller = new AbortController()
    setLoading(true); setError(null)
    creationApi.read(id, controller.signal).then(value => { setWork(value); setEditTitle(value.title); setEditBody(value.body) }).catch((cause: unknown) => { if (!controller.signal.aborted) setError(cause instanceof ApiError && cause.status === 404 ? '找不到这篇已保存作品。请从“我的作品”重新打开。' : cause instanceof Error ? cause.message : '作品读取失败。') }).finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [workId])

  useEffect(() => {
    if (!isDirty) return
    const beforeUnload = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = '' }
    window.addEventListener('beforeunload', beforeUnload)
    return () => window.removeEventListener('beforeunload', beforeUnload)
  }, [isDirty])

  const current = work ?? (!workId && generated ? { work_id: 0, title: generated.title, body: generated.text, configuration: generated.configuration, model_name: generated.model } : null)
  const context = (current?.configuration.creation_context ?? current?.configuration) as { channel?: string; genre?: string; display_name?: string; strategy?: string } | undefined
  const generationMetadata = current?.configuration.generation_metadata as { generated_at?: string } | undefined
  const paragraphs = useMemo(() => (current?.body ?? '').split(/\r?\n/), [current?.body])
  const chapters = paragraphs.map((line, index) => ({ line: line.trim(), index })).filter(item => item.line && isChapterHeading(item.line))
  const selections = current?.configuration.final_selection as { platform_original_tags?: Array<{ platform?: string; tag?: string }>; selected_features?: Array<{ name?: string; feature_name?: string; feature_id?: string; dimension?: string }> } | undefined

  async function saveEdit() {
    if (!work || !editTitle.trim() || !editBody.trim()) { setError('标题和正文不能为空。'); return }
    setSaving(true); setError(null)
    try {
      const updated = await creationApi.update(work.work_id, { title: editTitle.trim(), body: editBody })
      setWork(updated); setEditTitle(updated.title); setEditBody(updated.body); setEditing(false)
      await queryClient.invalidateQueries({ queryKey: ['writing-works'] })
    } catch (cause) { setError(cause instanceof Error ? cause.message : '保存修改失败。') }
    finally { setSaving(false) }
  }

  async function deleteWork() {
    if (!work || !window.confirm(`确定删除“${work.title}”（作品 ID ${work.work_id}）吗？这只会删除此创作作品，不会影响采集的市场作品和榜单记录。`)) return
    setDeleting(true); setError(null)
    try {
      await creationApi.remove(work.work_id)
      await queryClient.invalidateQueries({ queryKey: ['writing-works'] })
      navigate('/user/works', { replace: true, state: { deletedWorkId: work.work_id } })
    } catch (cause) { setError(cause instanceof Error ? cause.message : '删除失败，原作品仍保留。') }
    finally { setDeleting(false) }
  }

  async function retrySave() {
    if (!generated) return
    setSaving(true); setError(null)
    try {
      const creationContext = generated.configuration.creation_context as { channel?: 'male' | 'female'; display_name?: string } | undefined
      const saved = await creationApi.save({ title: generated.title, body: generated.text, channel: creationContext?.channel ?? (generated.configuration.channel as 'male' | 'female' | undefined) ?? 'male', genre: generated.genre, original_category: String(creationContext?.display_name ?? generated.configuration.display_name ?? generated.genre), strategy: (generated.strategy || 'heat') as 'heat' | 'robust' | 'innovation' | 'explore', configuration: generated.configuration, model_name: generated.model })
      setDraftGenerated({ text: generated.text, model: generated.model, configuration: generated.configuration })
      markGeneratedSaved(saved.work_id)
      setWork(saved)
      navigate(`/user/works/${saved.work_id}/read`, { replace: true, state: { saved: true } })
    } catch (cause) { setError(`保存失败：${cause instanceof Error ? cause.message : '请稍后重试'}。正文仍保留在当前页面，可再次保存。`) }
    finally { setSaving(false) }
  }

  async function copyBody() {
    if (!current) return
    try { await navigator.clipboard.writeText(current.body); setError('正文已复制到剪贴板。') }
    catch { setError('浏览器未允许剪贴板访问，请在正文中手动选择复制。') }
  }

  return <article className="reader-page">
    <div className="reader-toolbar"><div className="reader-toolbar-group"><Link className="reader-link" to="/user/works">返回作品列表</Link><Link className="reader-link" to="/user/create">返回创作工作台</Link></div><span className={`reader-status ${isPersisted ? 'is-saved' : ''}`}>{isPersisted ? '已保存' : '尚未保存'}</span></div>
    {blocker.state === 'blocked' && <div className="create-alert create-alert-warning" role="alertdialog" aria-label="未保存修改"><b>!</b><div><strong>有尚未保存的修改</strong><p>离开此页会丢弃当前编辑内容。</p></div><button className="reader-link danger-link" onClick={() => blocker.proceed?.()}>放弃并离开</button><button className="reader-link" onClick={() => blocker.reset?.()}>继续编辑</button></div>}
    {loading && <p className="create-hint">正在读取已保存作品…</p>}
    {error && <div className="create-alert create-alert-warning" role={error.includes('复制') ? 'status' : 'alert'}><b>!</b><div><strong>{error.includes('复制') ? '操作提示' : '阅读或保存状态提示'}</strong><p>{error}</p></div>{workId && !work && <button className="create-secondary" onClick={() => navigate('/user/works')}>回到作品列表</button>}</div>}
    {!loading && current && <>
      <div className="reader-settings" aria-label="阅读设置"><label>字号</label><button onClick={() => setFontSize(value => Math.max(16, value - 1))}>A−</button><span>{fontSize}px</span><button onClick={() => setFontSize(value => Math.min(22, value + 1))}>A+</button><label>行距</label><button onClick={() => setLineHeight(value => Math.max(1.7, Math.round((value - .1) * 10) / 10))}>−</button><span>{lineHeight.toFixed(1)}</span><button onClick={() => setLineHeight(value => Math.min(2.1, Math.round((value + .1) * 10) / 10))}>+</button><button onClick={() => setWarm(value => !value)}>{warm ? '暖白背景' : '纯白背景'}</button><button onClick={() => void copyBody()}>复制正文</button><span>共 {countWords(current.body).toLocaleString()} 字</span></div>
      {chapters.length > 0 && <details className="reader-chapter-nav"><summary>章节导航（{chapters.length}）</summary><nav aria-label="章节目录">{chapters.map(item => <a key={item.index} href={`#reader-line-${item.index}`}>{item.line}</a>)}</nav></details>}
      {editing && isPersisted && work ? <section className="reader-edit-panel" aria-label="编辑作品"><label>作品标题<input value={editTitle} onChange={event => setEditTitle(event.target.value)} maxLength={300} /></label><label>小说正文<textarea value={editBody} onChange={event => setEditBody(event.target.value)} rows={24} /></label><div className="reader-toolbar-group"><button className="create-primary" disabled={saving || !editTitle.trim() || !editBody.trim()} onClick={() => void saveEdit()}>{saving ? '正在保存…' : '保存修改'}</button><button className="reader-link" onClick={() => { if (!isDirty || window.confirm('放弃尚未保存的修改吗？')) { setEditTitle(work.title); setEditBody(work.body); setEditing(false) } }}>取消编辑</button></div></section> : <div className={`reader-paper ${warm ? 'reader-bg-warm' : 'reader-bg-white'}`}><h1>{current.title}</h1><div className="reader-meta"><span>{context?.channel === 'female' ? '女频' : context?.channel === 'male' ? '男频' : '频道信息暂不可用'} · {context?.genre || generated?.genre || '题材信息暂不可用'}{context?.display_name ? ` · ${context.display_name}` : ''}</span><span>{strategyLabel(context?.strategy ?? generated?.strategy)}</span><span>生成时间：{generationMetadata?.generated_at ? new Date(generationMetadata.generated_at).toLocaleString() : '以作品记录时间为准'}</span><span>{current.model_name || '模型信息不可用'}</span>{work?.updated_at && <span>最近修改：{new Date(work.updated_at).toLocaleString()}</span>}<span>{isPersisted ? `已保存 · ID ${work?.work_id}` : '本次会话临时内容 · 尚未保存'}</span></div><div className="reader-content" style={{ fontSize, lineHeight }} aria-label="小说正文">{paragraphs.map((paragraph, index) => <p id={isChapterHeading(paragraph) ? `reader-line-${index}` : undefined} key={index}>{paragraph}</p>)}</div></div>}
      <details className="reader-configuration"><summary>查看本次创作配置</summary><dl><div><dt>创作方向</dt><dd>{context?.genre || '未记录'} · {context?.display_name || '未记录'}</dd></div><div><dt>策略</dt><dd>{strategyLabel(context?.strategy)}</dd></div><div><dt>用户要求</dt><dd>{String(current.configuration.user_prompt ?? current.configuration.user_requirements ?? '未记录')}</dd></div><div><dt>平台原始标签</dt><dd>{selections?.platform_original_tags?.map(item => `${item.platform ?? ''}:${item.tag ?? ''}`).join('、') || '未选择'}</dd></div><div><dt>标准特征</dt><dd>{selections?.selected_features?.map(item => item.name ?? item.feature_name ?? item.feature_id ?? '').filter(Boolean).join('、') || '未选择'}</dd></div></dl></details>
      {isPersisted && work ? <div className="reader-toolbar"><div className="reader-toolbar-group"><button className="reader-link" onClick={() => { setEditTitle(work.title); setEditBody(work.body); setEditing(true); setError(null) }}>{editing ? '继续编辑' : '编辑作品'}</button><button className="reader-link danger-link" disabled={deleting} onClick={() => void deleteWork()}>{deleting ? '正在删除…' : '删除作品'}</button><button className="reader-link" onClick={() => navigate(`/user/works/${work?.work_id}/continue`)}>基于此作品继续创作</button></div></div> : generated && <div className="reader-toolbar"><span className="reader-status">生成已完成，正文尚未保存</span><button className="create-primary" disabled={saving} onClick={() => void retrySave()}>{saving ? '正在保存…' : '保存作品'}</button></div>}
    </>}
    {!loading && !current && !error && <div className="user-empty">没有可阅读的正文。请从创作工作台生成故事，或从我的作品打开已保存作品。</div>}
  </article>
}
