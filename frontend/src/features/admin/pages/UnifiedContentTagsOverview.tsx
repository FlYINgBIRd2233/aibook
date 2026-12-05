import { useMemo, useState } from 'react'
import { Alert, Button, Card, Descriptions, Empty, Form, Input, Modal, Popconfirm, Select, Space, Tag, Tooltip, Typography, message } from 'antd'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiFetch } from '../../../shared/api/client'

type Source = 'all' | 'author' | 'platform' | 'new'
type GenderScope = 'male' | 'female'
type Dimension = { tier1_id: string; name: string; description?: string; review_status: string }
type Category = { tier2_id: string; tier1_id: string; tier1_name: string; name: string; description?: string; review_status: string; tier3_count?: number }
type Concept = { standard_concept_id: string; name: string; description?: string; tier1_id?: string; tier1_name?: string; tier2_id?: string; tier2_name?: string; review_status: string; work_count: number; source_type?: string; applicability_genres?: string }
type Candidate = { candidate_id: string; name: string; description?: string; evidence_text?: string; level: string; tier1_id?: string; tier2_id?: string; status: string; proposed_source: string; applicability_genres?: string }
type Taxonomy = { dimensions: Dimension[]; categories: Category[]; tags: Concept[]; candidates: Candidate[]; counts: Record<string, number>; source_counts: Record<string, number> }
type SourceRow = { source_tag_id: number; source_type: 'author_self_tag' | 'platform_original_tag'; work_pk: number; title?: string; platform: string; gender_group?: string; raw_tag: string; original_text?: string; normalized_text?: string; review_status?: string; standard_concept_id?: string; mapped_tier2_id?: string; mapping_status?: string; original_block?: string; ordinal?: number; source_field?: string; detection_method?: string; detection_confidence?: string; evidence_start?: number; evidence_end?: number; review_description?: string; [key: string]: unknown }
type SourcePage = { total: number; items: SourceRow[]; platforms: string[] }
type RecordItem = { key: string; source: 'author' | 'platform' | 'new' | 'standard'; id: string; name: string; status: string; dimensionId?: string; tier2Id?: string; description?: string; original?: string; block?: string; platform?: string; gender?: string; work?: string; workPk?: number; confidence?: string; raw: SourceRow | Candidate | Concept | Category }
type TagGroup = { name: string; records: RecordItem[] }
type AuditEvent = { audit_id: number; action: string; action_type: string; old_status?: string; new_status?: string; review_note?: string; reviewer?: string; created_at: string }

const base = '/api/v1/admin/tag-taxonomy'
const sourceMeta = { author: { label: '作者自标', color: 'green' }, platform: { label: '平台原始', color: 'orange' }, new: { label: '新增标签', color: 'purple' }, standard: { label: '标准词库', color: 'cyan' } } as const
const statusText: Record<string, string> = { pending: '待审核', approved: '已通过', rejected: '已驳回', source_only: '原始记录 / 待映射' }
const themes = ['lavender', 'mint', 'peach', 'sky', 'lemon', 'rose']
const normalizeName = (text: string) => text.normalize('NFKC').trim()
const post = (path: string, body: unknown) => apiFetch(path, { method: 'POST', body: JSON.stringify(body) })
const put = (path: string, body: unknown) => apiFetch(path, { method: 'PUT', body: JSON.stringify(body) })

async function readSource(sourceType: SourceRow['source_type'], gender: GenderScope, signal?: AbortSignal) {
  const params = new URLSearchParams({ source_type: sourceType, gender, limit: '5000', offset: '0' })
  return apiFetch<SourcePage>(`${base}/sources?${params}`, { signal })
}

export function UnifiedContentTagsOverview({ source, gender }: { source: Source; gender: GenderScope }) {
  const client = useQueryClient()
  const [search, setSearch] = useState('')
  const [platform, setPlatform] = useState<string>()
  const [reviewStatus, setReviewStatus] = useState<string>()
  const [dimension, setDimension] = useState<string>()
  const [tier2, setTier2] = useState<string>()
  const [detail, setDetail] = useState<TagGroup | null>(null)
  const [editRecord, setEditRecord] = useState<RecordItem | null>(null)
  const [editGroup, setEditGroup] = useState<TagGroup | null>(null)
  const [editName, setEditName] = useState('')
  const [editDescription, setEditDescription] = useState('')
  const [newFor, setNewFor] = useState<{ kind: 'tier2' | 'tier3'; dimension?: Dimension; category?: Category } | null>(null)
  const [newName, setNewName] = useState('')
  const [newDescription, setNewDescription] = useState('')
  const [authorReviewGroup, setAuthorReviewGroup] = useState<TagGroup | null>(null)
  const [authorTier2Id, setAuthorTier2Id] = useState<string>()
  const [mappingRecord, setMappingRecord] = useState<RecordItem | null>(null)
  const [mappingValue, setMappingValue] = useState<string>()
  const [collapsed, setCollapsed] = useState<Set<string> | null>(null)
  const [expandedRegions, setExpandedRegions] = useState<Set<string>>(() => new Set())
  const taxonomy = useQuery({ queryKey: ['admin-tag-taxonomy'], queryFn: ({ signal }) => apiFetch<Taxonomy>(base, { signal }), retry: false })
  const sources = useQuery({ queryKey: ['unified-content-tag-sources-v3', gender], queryFn: async ({ signal }) => Promise.all([readSource('author_self_tag', gender, signal), readSource('platform_original_tag', gender, signal)]), retry: false })
  const refresh = () => { void client.invalidateQueries({ queryKey: ['admin-tag-taxonomy'] }); void client.invalidateQueries({ queryKey: ['unified-content-tag-sources-v3', gender] }) }

  const saveCategoryOrTag = useMutation({ mutationFn: async () => {
    if (!newFor || !newName.trim()) throw new Error('请输入名称')
    return newFor.kind === 'tier2'
      ? post(`${base}/categories`, { name: newName.trim(), description: newDescription.trim(), tier1_id: newFor.dimension!.tier1_id })
      : post(`${base}/tags`, { name: newName.trim(), description: newDescription.trim(), tier2_id: newFor.category!.tier2_id })
  }, onSuccess: () => { message.success('已提交，等待审核'); setNewFor(null); setNewName(''); setNewDescription(''); refresh() }, onError: e => message.error(e instanceof Error ? e.message : '提交失败') })
  const saveRecord = useMutation({ mutationFn: async () => {
    if (!editRecord) return
    if (editRecord.source === 'author' && editGroup) return put(`${base}/sources/author-tags/edit-group`, { normalized_name: editGroup.name, gender, new_name: editName, review_description: editDescription })
    if (editRecord.source === 'author') return put(`${base}/sources/${editRecord.id}`, { normalized_text: editName, review_description: editDescription })
    if (editRecord.source === 'new' && 'candidate_id' in editRecord.raw) {
      const candidate = editRecord.raw as Candidate
      return put(`${base}/candidates/${candidate.candidate_id}`, { level: candidate.level, name: editName, description: editDescription, tier1_id: candidate.tier1_id ?? null, tier2_id: candidate.tier2_id ?? null, proposed_source: candidate.proposed_source, evidence_text: candidate.evidence_text ?? '', applicability_genres: [] })
    }
    if (editRecord.source === 'new' && 'tier2_id' in editRecord.raw && !('candidate_id' in editRecord.raw)) {
      const category = editRecord.raw as Category
      return put(`${base}/categories/${category.tier2_id}`, { name: editName, description: editDescription, tier1_id: category.tier1_id })
    }
    if (editRecord.source === 'standard' && 'standard_concept_id' in editRecord.raw) {
      const concept = editRecord.raw as Concept
      return put(`${base}/tags/${concept.standard_concept_id}`, { name: editName, description: editDescription, tier2_id: concept.tier2_id, applicability_genres: JSON.parse(concept.applicability_genres || '[]') })
    }
    throw new Error('该来源记录不支持编辑名称')
  }, onSuccess: () => { message.success('已保存'); setEditRecord(null); setEditGroup(null); refresh() }, onError: e => message.error(e instanceof Error ? e.message : '保存失败') })
  const removeRecord = useMutation({ mutationFn: (item: RecordItem) => {
    if (item.source === 'standard') return apiFetch(`${base}/tags/${item.id}`, { method: 'DELETE' })
    if (item.source === 'new' && item.id.startsWith('candidate_')) return apiFetch(`${base}/candidates/${item.id}`, { method: 'DELETE' })
    if ('tier2_id' in item.raw && item.source === 'new' && !('candidate_id' in item.raw)) return apiFetch(`${base}/categories/${item.id}`, { method: 'DELETE' })
    return Promise.reject(new Error('来源记录不支持删除；保留原始记录'))
  }, onSuccess: () => { message.success('已删除'); refresh() }, onError: e => message.error(e instanceof Error ? e.message : '删除失败') })
  const review = useMutation({ mutationFn: ({ item, status }: { item: RecordItem; status: string }) => {
    if (item.source === 'author') return post(`${base}/sources/${item.id}/review`, { status, review_note: '' })
    if (item.source === 'new') return post(`${base}/candidates/${item.id}/review`, { status })
    if (item.source === 'standard' && (item.raw as Concept).source_type === 'author_self_tag') return put(`${base}/tags/${item.id}/review`, { status })
    return Promise.reject(new Error('该来源不提供审核状态变更'))
  }, onSuccess: () => { message.success('审核状态已更新'); refresh() }, onError: e => message.error(e instanceof Error ? e.message : '审核失败') })
  const requestReview = (item: RecordItem, status: string) => {
    const run = () => review.mutate({ item, status })
    if (status === 'pending') Modal.confirm({ title: '撤回审核', content: '确定撤回本次审核吗？撤回后记录将恢复为待审核状态。', okText: '确认撤回', cancelText: '取消', onOk: run })
    else run()
  }
  const reviewAuthorGroup = useMutation({ mutationFn: ({ group, status, tier2_id }: { group: TagGroup; status: string; tier2_id?: string }) => post(`${base}/sources/author-tags/review-group`, { normalized_name: group.name, gender, status, tier2_id, review_note: '' }), onSuccess: result => { message.success('标签组审核完成'); setAuthorReviewGroup(null); setAuthorTier2Id(undefined); refresh(); void result }, onError: e => message.error(e instanceof Error ? e.message : '标签组审核失败') })
  const mapping = useMutation({ mutationFn: () => {
    if (!mappingRecord) return Promise.resolve()
    return put(`${base}/sources/${mappingRecord.id}/mapping-group?gender=${gender}`, { tier2_id: null, standard_concept_id: mappingValue || null })
  }, onSuccess: () => { message.success('映射已保存'); setMappingRecord(null); refresh() }, onError: e => message.error(e instanceof Error ? e.message : '映射失败') })

  const dimensions = taxonomy.data?.dimensions ?? []
  const categories = taxonomy.data?.categories ?? []
  const records = useMemo(() => {
    const data = taxonomy.data
    if (!data) return [] as RecordItem[]
    // The current formal taxonomy has no gender scope and belongs to the male
    // dictionary. Never project it into the female channel.
    const conceptById = new Map((gender === 'male' ? data.tags : []).map(row => [row.standard_concept_id, row]))
    const categoryById = new Map((gender === 'male' ? data.categories : []).map(row => [row.tier2_id, row]))
    const result: RecordItem[] = []
    const addSource = (row: SourceRow, kind: 'author' | 'platform') => {
      const concept = row.standard_concept_id ? conceptById.get(row.standard_concept_id) : undefined
      const parent = !concept && row.mapped_tier2_id ? categoryById.get(row.mapped_tier2_id) : undefined
      result.push({ key: `${kind}:${row.source_tag_id}`, source: kind, id: String(row.source_tag_id), name: row.normalized_text || row.raw_tag, status: row.review_status || (kind === 'platform' ? 'source_only' : 'pending'), dimensionId: concept?.tier1_id ?? parent?.tier1_id, tier2Id: concept?.tier2_id ?? parent?.tier2_id, original: row.raw_tag, block: row.original_block, platform: row.platform, gender: row.gender_group || 'unknown', work: row.title, workPk: row.work_pk, confidence: row.detection_confidence, raw: row })
    }
    if (source === 'all' || source === 'author') (sources.data?.[0].items ?? []).forEach(row => addSource(row, 'author'))
    if (source === 'all' || source === 'platform') (sources.data?.[1].items ?? []).forEach(row => addSource(row, 'platform'))
    if (gender === 'male' && (source === 'all' || source === 'new' || source === 'author')) {
      // Taxonomy candidates have no gender/work key in the current schema;
      // they are excluded from both channels instead of being guessed.
      const sourceConcepts = data.tags.filter(tag => {
        if (!tag.source_type || tag.source_type === 'dictionary') return false
        if (source === 'author') return tag.source_type === 'author_self_tag'
        if (source === 'new') return tag.source_type !== 'author_self_tag'
        return true
      })
      for (const row of sourceConcepts) {
        result.push({ key: `standard:${row.standard_concept_id}`, source: 'standard', id: row.standard_concept_id, name: row.name, status: row.review_status, dimensionId: row.tier1_id, tier2Id: row.tier2_id, description: row.description, gender, raw: row })
      }
    }
    if (source === 'all' && gender === 'male') {
      for (const row of data.tags.filter(tag => !tag.source_type || tag.source_type === 'dictionary')) result.push({ key: `standard:${row.standard_concept_id}`, source: 'standard', id: row.standard_concept_id, name: row.name, status: row.review_status, dimensionId: row.tier1_id, tier2Id: row.tier2_id, description: row.description, raw: row })
    }
    return result
  }, [taxonomy.data, sources.data, source, gender])

  const platforms = [...new Set((sources.data ?? []).flatMap(page => page.items.map(item => item.platform)))].sort((a, b) => a.localeCompare(b, 'zh-CN'))
  const scopedCategories = gender === 'male' ? categories.filter(item => item.review_status === 'approved') : []
  const scopedDimensions = dimensions
  const normalizedQuery = search.trim().toLocaleLowerCase()
  const visibleRecords = records.filter(row => (!row.workPk || row.gender === gender) && (!platform || row.platform === platform) && (!reviewStatus || row.status === reviewStatus) && (!dimension || row.dimensionId === dimension) && (!tier2 || row.tier2Id === tier2) && (!normalizedQuery || `${row.name} ${row.description ?? ''} ${row.original ?? ''} ${row.block ?? ''} ${row.id} ${row.work ?? ''}`.toLocaleLowerCase().includes(normalizedQuery)))
  const completeSourceGroups = (filtered: RecordItem[], kind: RecordItem['source']) => {
    const names = new Set(filtered.filter(item => item.source === kind).map(item => normalizeName(item.name)))
    return records.filter(item => item.source === kind && item.gender === gender && names.has(normalizeName(item.name)))
  }
  const openGroup = (group: TagGroup) => {
    const name = normalizeName(group.name)
    const groupSource = group.records[0]?.source
    const matchingRecords = records.filter(item => item.source === groupSource && item.gender === gender && normalizeName(item.name) === name)
    setDetail({ name, records: matchingRecords.length ? matchingRecords : group.records })
  }
  const beginAuthorEdit = (group: TagGroup) => {
    const first = group.records[0]
    if (!first) return
    const formal = first.source === 'standard'
    setEditGroup(formal ? null : group); setEditRecord(first); setEditName(group.name)
    setEditDescription(formal ? (first.description ?? '') : group.records.map(row => String((row.raw as SourceRow).review_description ?? '')).find(Boolean) ?? '')
  }
  const requestAuthorGroupReview = (group: TagGroup, status: string) => {
    if (group.records.every(item => item.source === 'standard')) {
      requestReview(group.records[0], status)
      return
    }
    if (status === 'approved') {
      setAuthorReviewGroup(group)
      setAuthorTier2Id(undefined)
      return
    }
    const action = () => reviewAuthorGroup.mutate({ group, status })
    if (status === 'pending') Modal.confirm({ title: '撤回标签组审核', content: '确定撤回该名称组的审核吗？尚未清理的来源记录将恢复为待审核。', okText: '确认撤回', cancelText: '取消', onOk: action })
    else Modal.confirm({ title: '驳回标签组', content: `将一次驳回“${group.name}”在当前频道的 ${group.records.length} 条作者来源记录。`, okText: '确认驳回', cancelText: '取消', onOk: action })
  }
  const exportCsv = () => {
    const quote = (value: unknown) => `"${String(value ?? '').replaceAll('"', '""')}"`
    const rows = [['名称','来源','审核状态','一级维度','二级分类','平台','性别','作品ID','作品名称','原始表达','原始标签块','ID']]
    const nameByDimension = new Map(dimensions.map(item => [item.tier1_id, item.name]))
    const nameByCategory = new Map(categories.map(item => [item.tier2_id, item.name]))
    visibleRecords.forEach(item => rows.push([item.name, sourceMeta[item.source].label, statusText[item.status] ?? item.status, nameByDimension.get(item.dimensionId ?? '') ?? '', nameByCategory.get(item.tier2Id ?? '') ?? '', item.platform ?? '', item.gender ?? '', String(item.workPk ?? ''), item.work ?? '', item.original ?? '', item.block ?? '', item.id]))
    const blob = new Blob(['\ufeff' + rows.map(row => row.map(quote).join(',')).join('\r\n')], { type: 'text/csv;charset=utf-8' })
    const url = URL.createObjectURL(blob); const link = document.createElement('a'); link.href = url; link.download = 'content-tags-filtered.csv'; link.click(); URL.revokeObjectURL(url)
  }

  return <div className="content-tags-v2">
    {(taxonomy.error || sources.error) && <Alert type="error" showIcon message="内容标签数据读取失败" description={String(taxonomy.error ?? sources.error)} action={<Button onClick={() => { void taxonomy.refetch(); void sources.refetch() }}>重试</Button>} />}
    <Card className="content-tags-filter-card" variant="borderless">
      <Space wrap size={[10, 10]} className="content-tags-filter-row">
        <Input.Search allowClear value={search} onChange={event => setSearch(event.target.value)} placeholder="搜索标签、描述、原始表达或 ID" style={{ width: 290 }} />
        <Select allowClear aria-label="平台筛选" placeholder="平台" value={platform} onChange={setPlatform} style={{ width: 150 }} options={platforms.map(value => ({ value, label: value }))} />
        <Select allowClear aria-label="审核状态筛选" placeholder="审核状态" value={reviewStatus} onChange={setReviewStatus} style={{ width: 145 }} options={[{ value: 'pending', label: '待审核' }, { value: 'approved', label: '已通过' }, { value: 'rejected', label: '已驳回' }, { value: 'source_only', label: '原始 / 待映射' }]} />
        <Select allowClear aria-label="一级维度筛选" placeholder="一级维度" value={dimension} onChange={value => { setDimension(value); setTier2(undefined) }} style={{ width: 170 }} options={dimensions.map(item => ({ value: item.tier1_id, label: item.name }))} />
        <Select allowClear aria-label="二级分类筛选" placeholder="二级分类" value={tier2} onChange={setTier2} style={{ width: 190 }} options={scopedCategories.filter(item => !dimension || item.tier1_id === dimension).map(item => ({ value: item.tier2_id, label: item.name }))} />
        <Button onClick={exportCsv}>导出当前筛选 CSV</Button>
      </Space>
    </Card>

    {taxonomy.isLoading || sources.isLoading ? <Card loading /> : <Space orientation="vertical" size={18} style={{ display: 'flex' }}>
      <div className="content-tags-scope-summary" aria-live="polite">
        <span>当前频道：<strong>{gender === 'male' ? '男频' : '女频'}</strong></span>
        <span>作者自标 {visibleRecords.filter(item => item.source === 'author').length}</span>
        <span>平台原始 {visibleRecords.filter(item => item.source === 'platform').length}</span>
        <span>新增候选 {visibleRecords.filter(item => item.source === 'new' && item.id.startsWith('candidate_')).length}</span>
        <span>当前记录 {visibleRecords.length}</span>
      </div>

      {(source === 'all' || source === 'author') && <UnclassifiedSourceRegion title="作者自标 · 待审核/待归类" source="author" records={completeAuthorQueueGroups(visibleRecords.filter(item => (item.source === 'author' && (item.status === 'pending' || !item.dimensionId)) || (item.source === 'standard' && (item.raw as Concept).source_type === 'author_self_tag' && item.status !== 'approved')), records, gender)} gender={gender} onOpen={openGroup} onReview={requestAuthorGroupReview} onEdit={beginAuthorEdit} onMap={record => { setMappingRecord(record); setMappingValue((record.raw as SourceRow).standard_concept_id) }} expanded={expandedRegions.has('author')} onToggle={() => setExpandedRegions(current => toggleSet(current, 'author'))} />}
      {(source === 'all' || source === 'platform') && <UnclassifiedSourceRegion title="平台原始 · 待归类" source="platform" records={completeSourceGroups(visibleRecords.filter(item => item.source === 'platform' && !item.dimensionId), 'platform')} gender={gender} onOpen={openGroup} onReview={(record, status) => requestReview(record as RecordItem, status)} onEdit={record => { setEditRecord(record); setEditName(record.name); setEditDescription(record.description ?? '') }} onMap={record => { setMappingRecord(record); setMappingValue((record.raw as SourceRow).standard_concept_id) }} expanded={expandedRegions.has('platform')} onToggle={() => setExpandedRegions(current => toggleSet(current, 'platform'))} />}
      {(source === 'all' || source === 'new') && <UnclassifiedSourceRegion title="新增标签 · 待审核" source="new" records={visibleRecords.filter(item => item.source === 'new' && item.id.startsWith('candidate_') && item.status === 'pending')} gender={gender} onOpen={openGroup} onReview={requestReview} onEdit={record => { setEditRecord(record); setEditName(record.name); setEditDescription(record.description ?? '') }} onMap={() => undefined} expanded={expandedRegions.has('new')} onToggle={() => setExpandedRegions(current => toggleSet(current, 'new'))} />}

      {scopedDimensions.map((dimensionItem, index) => {
        const cats = scopedCategories.filter(item => item.tier1_id === dimensionItem.tier1_id)
        const items = visibleRecords.filter(item => item.source === 'standard' && item.status === 'approved' && item.dimensionId === dimensionItem.tier1_id)
        const open = collapsed ? !collapsed.has(dimensionItem.tier1_id) : index === 0
        const toggle = () => setCollapsed(current => {
          const next = current ?? new Set(scopedDimensions.filter((_, i) => i !== 0).map(item => item.tier1_id))
          const copy = new Set(next)
          if (copy.has(dimensionItem.tier1_id)) copy.delete(dimensionItem.tier1_id)
          else copy.add(dimensionItem.tier1_id)
          return copy
        })
        return <DimensionCard key={dimensionItem.tier1_id} dimension={dimensionItem} index={index} theme={themes[index % themes.length]} categories={cats} records={items} open={open} onToggle={toggle} onAddTier2={() => { if (gender !== 'male') return; setNewFor({ kind: 'tier2', dimension: dimensionItem }); setNewName(''); setNewDescription('') }} onOpen={openGroup} onEdit={record => { setEditRecord(record); setEditName(record.name); setEditDescription(record.description ?? ('review_description' in record.raw ? String(record.raw.review_description ?? '') : '')) }} onReview={requestReview} onDelete={item => removeRecord.mutate(item)} onMap={record => { setMappingRecord(record); setMappingValue((record.raw as SourceRow).standard_concept_id) }} onAddTier3={category => { setNewFor({ kind: 'tier3', category }); setNewName(''); setNewDescription('') }} canEditTaxonomy={gender === 'male'} />
      })}
      {!visibleRecords.length && <Empty description="当前筛选没有匹配记录" />}
    </Space>}

    <Modal title={`“${detail?.name ?? ''}”来源明细`} open={Boolean(detail)} onCancel={() => setDetail(null)} footer={<Button onClick={() => setDetail(null)}>关闭</Button>} centered width={920} style={{ maxWidth: 'calc(100vw - 32px)' }}>
      {detail && <Space orientation="vertical" size={12} style={{ display: 'flex' }}><Typography.Text type="secondary">聚合仅用于查看；下方每条来源记录保留独立原文、分类归属、审核状态及操作。</Typography.Text>{detail.records.map(item => <Card key={item.key} size="small" className="content-tags-source-record"><Space align="start" wrap><Tag color={sourceMeta[item.source].color}>{sourceMeta[item.source].label}</Tag><Tag color={item.status === 'approved' ? 'green' : item.status === 'rejected' ? 'red' : 'gold'}>{statusText[item.status] ?? item.status}</Tag><Typography.Text strong>{item.name}</Typography.Text></Space><Descriptions size="small" column={{ xs: 1, sm: 2 }} style={{ marginTop: 10 }} items={[
        { key: 'raw', label: '原始表达', children: item.original ?? item.description ?? item.name }, { key: 'block', label: '原始标签块', children: item.block ?? '—' }, { key: 'taxonomy', label: '分类归属', children: `${dimensions.find(row => row.tier1_id === item.dimensionId)?.name ?? '待归类'} / ${categories.find(row => row.tier2_id === item.tier2Id)?.name ?? '—'}` }, { key: 'work', label: '作品', children: item.work ? `${item.work}（${item.workPk}）` : '—' }, { key: 'platform', label: '平台 / 性别', children: `${item.platform ?? '—'} / ${item.gender ?? '—'}` }, { key: 'position', label: '位置 / 顺序', children: item.raw && 'evidence_start' in item.raw ? `${item.raw.evidence_start ?? '—'}–${item.raw.evidence_end ?? '—'} / ${item.raw.ordinal ?? '—'}` : '—' }, { key: 'confidence', label: '置信度', children: item.confidence ?? '—' }, { key: 'description', label: '说明 / 证据', children: item.description ?? item.original ?? '—' },
      ]} /><ReviewHistory item={item} /><Space wrap>{item.source === 'platform' && <Button size="small" onClick={() => { setMappingRecord(item); setMappingValue((item.raw as SourceRow).standard_concept_id) }}>维护标准映射</Button>}{item.source === 'standard' && (item.raw as Concept).source_type === 'author_self_tag' && <>{item.status === 'approved' ? <><Button size="small" onClick={() => requestReview(item, 'pending')}>撤回审核</Button><Button size="small" danger onClick={() => requestReview(item, 'rejected')}>驳回</Button></> : <><Button size="small" onClick={() => requestReview(item, 'pending')}>撤回审核</Button><Button size="small" onClick={() => requestReview(item, 'approved')}>重新通过</Button></>}</>}{item.source === 'new' && item.id.startsWith('candidate_') && <><Button size="small" onClick={() => { setEditRecord(item); setEditName(item.name); setEditDescription(item.description ?? '') }}>修改</Button>{item.status === 'pending' ? <><Button size="small" onClick={() => requestReview(item, 'approved')}>通过</Button><Button size="small" danger onClick={() => requestReview(item, 'rejected')}>驳回</Button></> : <><Button size="small" onClick={() => requestReview(item, 'pending')}>撤回审核</Button>{item.status === 'approved' ? <Button size="small" danger onClick={() => requestReview(item, 'rejected')}>驳回</Button> : <Button size="small" onClick={() => requestReview(item, 'approved')}>重新通过</Button>}</>}</>}{(item.source === 'standard' || (item.source === 'new' && !item.id.startsWith('candidate_'))) && <><Button size="small" onClick={() => { setEditRecord(item); setEditName(item.name); setEditDescription(item.description ?? '') }}>修改</Button><Popconfirm title="确认删除此标签记录？" description="系统会按现有关联保护规则拒绝不安全删除。" onConfirm={() => removeRecord.mutate(item)}><Button size="small" danger>删除</Button></Popconfirm></>}</Space></Card>)}</Space>}
    </Modal>
    <Modal title={editRecord?.source === 'new' && editRecord.raw && 'tier2_id' in editRecord.raw && !('candidate_id' in editRecord.raw) ? '编辑二级分类' : '编辑标签'} open={Boolean(editRecord)} confirmLoading={saveRecord.isPending} onCancel={() => setEditRecord(null)} onOk={() => saveRecord.mutate()} destroyOnHidden>
      <Space orientation="vertical" size={12} style={{ display: 'flex' }}><Input value={editName} onChange={event => setEditName(event.target.value)} placeholder="规范化名称" /><Input.TextArea rows={4} value={editDescription} onChange={event => setEditDescription(event.target.value)} placeholder="审核说明 / 标签描述" />{editRecord?.original && <Descriptions size="small" column={1} items={[{ key: 'raw', label: '只读原始表达', children: editRecord.original }, { key: 'block', label: '只读原始标签块', children: editRecord.block ?? '—' }]} />}</Space>
    </Modal>
    <Modal title={newFor?.kind === 'tier2' ? `新增「${newFor.dimension?.name ?? ''}」二级分类` : '新增三级标签'} open={Boolean(newFor)} confirmLoading={saveCategoryOrTag.isPending} onCancel={() => setNewFor(null)} onOk={() => saveCategoryOrTag.mutate()} destroyOnHidden>
      <Form layout="vertical"><Form.Item label="名称" required><Input autoFocus value={newName} onChange={event => setNewName(event.target.value)} /></Form.Item><Form.Item label="描述"><Input.TextArea rows={4} value={newDescription} onChange={event => setNewDescription(event.target.value)} /></Form.Item></Form><Typography.Text type="secondary">新增内容先进入待审核候选，不会直接发布。</Typography.Text>
    </Modal>
    <Modal title="平台原始标签映射" open={Boolean(mappingRecord)} confirmLoading={mapping.isPending} onCancel={() => setMappingRecord(null)} onOk={() => mapping.mutate()}><Select allowClear showSearch optionFilterProp="label" value={mappingValue} onChange={setMappingValue} style={{ width: '100%' }} placeholder="选择标准三级标签" options={(taxonomy.data?.tags ?? []).filter(item => item.review_status === 'approved').map(item => ({ value: item.standard_concept_id, label: `${item.tier1_name} / ${item.tier2_name} / ${item.name}` }))} /></Modal>
    <Modal title={`审核作者标签「${authorReviewGroup?.name ?? ''}」`} open={Boolean(authorReviewGroup)} confirmLoading={reviewAuthorGroup.isPending} onCancel={() => { setAuthorReviewGroup(null); setAuthorTier2Id(undefined) }} onOk={() => authorReviewGroup && authorTier2Id && reviewAuthorGroup.mutate({ group: authorReviewGroup, status: 'approved', tier2_id: authorTier2Id })} okText="通过并发布到正式标签" destroyOnHidden>
      <Typography.Paragraph>一次审核当前频道内 {authorReviewGroup?.records.length ?? 0} 条同名作者来源。系统将复用或创建一条正式标签，不建立作品关联，并清理对应的临时作者来源记录。</Typography.Paragraph>
      <Select showSearch optionFilterProp="label" value={authorTier2Id} onChange={setAuthorTier2Id} style={{ width: '100%' }} placeholder="选择已审核的二级分类" options={scopedCategories.filter(item => item.review_status === 'approved').map(item => ({ value: item.tier2_id, label: `${item.tier1_name} / ${item.name}` }))} />
    </Modal>
  </div>
}

function DimensionCard({ dimension, index, theme, categories, records, open, onToggle, onAddTier2, onOpen, onEdit, onReview, onDelete, onMap, onAddTier3, canEditTaxonomy }: { dimension: Dimension; index: number; theme: string; categories: Category[]; records: RecordItem[]; open: boolean; onToggle: () => void; onAddTier2: () => void; onOpen: (group: TagGroup) => void; onEdit: (record: RecordItem) => void; onReview: (item: RecordItem, status: string) => void; onDelete: (item: RecordItem) => void; onMap: (record: RecordItem) => void; onAddTier3: (category: Category) => void; canEditTaxonomy: boolean }) {
  const categoryRecord = (category: Category): RecordItem => ({ key: `category:${category.tier2_id}`, source: 'new', id: category.tier2_id, name: category.name, status: category.review_status, dimensionId: category.tier1_id, tier2Id: category.tier2_id, description: category.description, raw: category })
  return <Card className={`content-tags-dimension ${theme}`} title={<div className="content-tags-dimension-heading"><span className="content-tags-dimension-index">{String(index + 1).padStart(2, '0')}</span><div><Typography.Title level={4}>{dimension.name}</Typography.Title><Typography.Text>{categories.length} 个二级分类 · {records.length} 个正式三级标签</Typography.Text></div></div>} extra={<Space>{canEditTaxonomy && <Button onClick={onAddTier2}>新增二级分类</Button>}<Button type="link" onClick={onToggle}>{open ? '收起' : '展开'}</Button></Space>}>
    {open && <div className="content-tags-dimension-body">
      {categories.length ? categories.map(category => <CategorySection key={category.tier2_id} category={category} records={records.filter(item => item.tier2Id === category.tier2_id)} categoryRecord={categoryRecord(category)} canEditTaxonomy={canEditTaxonomy} onAddTier3={onAddTier3} onEdit={onEdit} onDelete={onDelete} onOpen={onOpen} onReview={onReview} onMap={onMap} />) : !records.length ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={canEditTaxonomy ? '当前维度暂无二级分类' : '当前频道暂无正式分类词库或已归类标签'} /> : null}
    </div>}
  </Card>
}

function CategorySection({ category, records, categoryRecord, canEditTaxonomy, onAddTier3, onEdit, onDelete, onOpen, onReview, onMap }: { category: Category; records: RecordItem[]; categoryRecord: RecordItem; canEditTaxonomy: boolean; onAddTier3: (category: Category) => void; onEdit: (record: RecordItem) => void; onDelete: (record: RecordItem) => void; onOpen: (group: TagGroup) => void; onReview: (record: RecordItem, status: string) => void; onMap: (record: RecordItem) => void }) {
  const [expanded, setExpanded] = useState(false)
  const approved = records.filter(item => item.status === 'approved')
  return <section className="content-tags-category">
    <header className="content-tags-category-heading"><button type="button" className="content-tags-disclosure" aria-expanded={expanded} onClick={() => setExpanded(value => !value)}><span aria-hidden="true">{expanded ? '−' : '+'}</span><div><Typography.Title level={5}>{category.name}</Typography.Title><Space wrap><Typography.Text type="secondary">{approved.length} 个正式三级标签</Typography.Text></Space></div></button><Space wrap>{canEditTaxonomy && <><Button size="small" onClick={() => onEdit(categoryRecord)}>修改分类</Button><Button size="small" onClick={() => onAddTier3(category)}>新增三级标签</Button><Popconfirm title="确认删除二级分类？" description="存在三级标签或候选时会被后端保护规则拦截。" onConfirm={() => onDelete(categoryRecord)}><Button size="small" danger>删除</Button></Popconfirm></>}</Space></header>
    {expanded && <div className="content-tags-category-content"><ReviewRegion label="正式标签" bucket="reviewed" groups={groupRecords(approved)} onOpen={onOpen} onEdit={onEdit} onReview={onReview} onDelete={onDelete} onMap={onMap} /></div>}
  </section>
}

function groupRecords(items: RecordItem[]) {
  const groups = new Map<string, TagGroup>()
  items.forEach(item => { const name = normalizeName(item.name); const group = groups.get(name) ?? { name, records: [] }; group.records.push(item); groups.set(name, group) })
  return [...groups.values()].sort((a, b) => a.name.localeCompare(b.name, 'zh-CN'))
}

function completeAuthorQueueGroups(filtered: RecordItem[], all: RecordItem[], gender: GenderScope) {
  const names = new Set(filtered.map(item => normalizeName(item.name)))
  return all.filter(item => item.gender === gender && names.has(normalizeName(item.name)) && (item.source === 'author' || (item.source === 'standard' && (item.raw as Concept).source_type === 'author_self_tag')))
}

function groupRenderKey(group: TagGroup) {
  return `${group.name}:${group.records.map(item => item.key).sort().join('|')}`
}

function toggleSet(current: Set<string>, value: string) {
  const next = new Set(current)
  if (next.has(value)) next.delete(value)
  else next.add(value)
  return next
}

function StatusBadges({ records }: { records: RecordItem[] }) {
  const counts = records.reduce<Record<string, number>>((result, item) => { result[item.status] = (result[item.status] ?? 0) + 1; return result }, {})
  const color = (status: string) => status === 'approved' ? 'green' : status === 'rejected' ? 'red' : 'gold'
  return <Space wrap size={[3, 3]}>{Object.entries(counts).map(([status, count]) => <Tag key={status} color={color(status)}>{statusText[status] ?? status} {count}</Tag>)}</Space>
}

function ReviewRegion({ label, bucket, groups, onOpen, onEdit, onReview, onDelete, onMap, maxRecords, expandControl = true }: { label: string; bucket: 'reviewed' | 'pending'; groups: TagGroup[]; onOpen: (group: TagGroup) => void; onEdit: (record: RecordItem) => void; onReview: (item: RecordItem, status: string) => void; onDelete: (item: RecordItem) => void; onMap: (record: RecordItem) => void; maxRecords?: number; expandControl?: boolean }) {
  const [expanded, setExpanded] = useState(false)
  const count = groups.reduce((total, group) => total + group.records.length, 0)
  let remaining = maxRecords ?? (expanded ? count : 6)
  const shownGroups = groups.flatMap(group => {
    if (remaining <= 0) return []
    const shown = group.records.slice(0, remaining)
    remaining -= shown.length
    return [{ ...group, records: shown }]
  })
  return <section className={`content-tags-review-region ${bucket}`}><header><Typography.Title level={5}>{label}</Typography.Title><Tag>{count} 条记录</Tag></header>{groups.length ? <><div className="content-tags-label-list">{shownGroups.map(group => <div className="content-tags-label-group" key={groupRenderKey(group)}><Button type="link" className="content-tags-label-name" onClick={() => onOpen(group)}>{group.name}</Button><Space wrap size={[4, 4]}>{[...new Set(group.records.map(item => item.source))].map(source => <Tag key={source} color={sourceMeta[source].color}>{sourceMeta[source].label}</Tag>)}<StatusBadges records={group.records} />{group.records.length > 1 && <Tag>{group.records.length} 条记录</Tag>}</Space><Space wrap className="content-tags-inline-actions">{group.records.map(item => <Tooltip key={item.key} title={`${sourceMeta[item.source].label} · ${statusText[item.status] ?? item.status}${item.work ? ` · ${item.work}` : ''}`}><span className="content-tags-record-actions">{item.source === 'author' && item.status === 'pending' && <><Button size="small" onClick={() => onReview(item, 'approved')}>通过</Button><Button size="small" danger onClick={() => onReview(item, 'rejected')}>驳回</Button></>}{item.source === 'author' && item.status !== 'pending' && <><Button size="small" onClick={() => onReview(item, 'pending')}>撤回审核</Button>{item.status === 'approved' ? <Button size="small" danger onClick={() => onReview(item, 'rejected')}>驳回</Button> : <Button size="small" onClick={() => onReview(item, 'approved')}>重新通过</Button>}</>}{item.source === 'new' && item.id.startsWith('candidate_') && item.status === 'pending' && <><Button size="small" onClick={() => onReview(item, 'approved')}>通过</Button><Button size="small" danger onClick={() => onReview(item, 'rejected')}>驳回</Button></>}{item.source === 'new' && item.id.startsWith('candidate_') && item.status !== 'pending' && <><Button size="small" onClick={() => onReview(item, 'pending')}>撤回审核</Button>{item.status === 'approved' ? <Button size="small" danger onClick={() => onReview(item, 'rejected')}>驳回</Button> : <Button size="small" onClick={() => onReview(item, 'approved')}>重新通过</Button>}</>}{item.source === 'platform' && <Button size="small" onClick={() => onMap(item)}>映射</Button>}{(item.source === 'author' || item.source === 'new' || item.source === 'standard') && <Button size="small" onClick={() => onEdit(item)}>修改</Button>}{(item.source === 'standard' || (item.source === 'new' && !item.id.startsWith('candidate_'))) && <Popconfirm title="确认删除？" onConfirm={() => onDelete(item)}><Button size="small" danger>删除</Button></Popconfirm>}</span></Tooltip>)}</Space></div>)}</div>{expandControl && maxRecords === undefined && count > 6 && <Button type="link" onClick={() => setExpanded(value => !value)}>{expanded ? '收起' : `展开全部（剩余 ${count - 6} 条）`}</Button>}</> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={`暂无${label}记录`} />}</section>
}

type UnclassifiedSourceRegionProps = {
  title: string
  records: RecordItem[]
  gender: GenderScope
  onOpen: (group: TagGroup) => void
  onMap: (record: RecordItem) => void
  expanded: boolean
  onToggle: () => void
} & (
  | { source: 'author'; onReview: (group: TagGroup, status: string) => void; onEdit: (group: TagGroup) => void }
  | { source: 'platform' | 'new'; onReview: (record: RecordItem, status: string) => void; onEdit: (record: RecordItem) => void }
)

function UnclassifiedSourceRegion({ title, source, records, gender, onOpen, onReview, onEdit, onMap, expanded, onToggle }: UnclassifiedSourceRegionProps) {
  const [visibleCount, setVisibleCount] = useState(8)
  const groups = useMemo(() => {
    const relevant = records.filter(row => row.gender === gender && (source !== 'author' || row.source === 'author' || (row.source === 'standard' && (row.raw as Concept).source_type === 'author_self_tag')) && (source !== 'platform' || row.source === 'platform') && (source !== 'new' || row.source === 'new'))
    return source === 'new' ? relevant.map(item => ({ name: item.name, records: [item] })) : groupRecords(relevant)
  }, [records, gender, source])
  const limited = groups.slice(0, visibleCount)
  return <Card className={`content-tags-unclassified source-${source}`} title={<Space><span>{title}</span><Tag>{groups.length} 项</Tag></Space>} extra={<Button type="link" aria-expanded={expanded} onClick={onToggle}>{expanded ? '收起' : '展开'}</Button>}>
    {expanded && <><Typography.Text className="content-tags-region-note">记录尚无可靠一级维度归属，保留在此供人工处理；不会按名称自动分配。</Typography.Text>
    {limited.length ? <div className="content-tags-label-list">{limited.map(group => <div className="content-tags-label-group" key={groupRenderKey(group)}><Button type="link" className="content-tags-label-name" onClick={() => onOpen(group)}>{group.name}</Button><Space wrap><Tag color={sourceMeta[source].color}>{sourceMeta[source].label}</Tag><StatusBadges records={group.records} /><Tag>关联记录 {group.records.length}</Tag>{source === 'author' && <Tag>关联作品 {new Set(group.records.map(item => item.workPk)).size}</Tag>}</Space><Space wrap className="content-tags-inline-actions">{source === 'author' ? <><Button size="small" onClick={() => onOpen(group)}>查看相关作品</Button><Button size="small" onClick={() => onEdit(group)}>修改</Button><Button size="small" type="primary" onClick={() => onReview(group, 'approved')}>通过</Button><Button size="small" danger onClick={() => onReview(group, 'rejected')}>驳回</Button>{!group.records.some(row => row.status === 'pending') && <Button size="small" onClick={() => onReview(group, 'pending')}>撤回审核</Button>}</> : source === 'platform' ? <Button size="small" onClick={() => onMap(group.records[0])}>映射此原始名称</Button> : <><Button size="small" onClick={() => onEdit(group.records[0])}>修改</Button><Button size="small" onClick={() => onReview(group.records[0], 'approved')}>通过</Button><Button size="small" danger onClick={() => onReview(group.records[0], 'rejected')}>驳回</Button></>}</Space></div>)}</div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无待处理记录" />}
    {groups.length > visibleCount && <Space className="content-tags-more-controls"><Button onClick={() => setVisibleCount(value => Math.min(value + 8, groups.length))}>查看更多（剩余 {groups.length - visibleCount} 项）</Button>{visibleCount > 8 && <Button type="link" onClick={() => setVisibleCount(8)}>收起列表</Button>}</Space>}</>}
  </Card>
}

function ReviewHistory({ item }: { item: RecordItem }) {
  const isAuthor = item.source === 'author'
  const isCandidate = item.source === 'new' && item.id.startsWith('candidate_')
  const isPromotedAuthorTag = item.source === 'standard' && (item.raw as Concept).source_type === 'author_self_tag'
  const query = useQuery({
    queryKey: ['content-tag-review-history', item.key],
    enabled: isAuthor || isCandidate || isPromotedAuthorTag,
    queryFn: ({ signal }) => {
      const url = isAuthor
        ? `${base}/sources/managed/review-history?record_type=content_tag&record_id=${encodeURIComponent(item.id)}`
        : isCandidate ? `${base}/candidates/${encodeURIComponent(item.id)}/history` : `${base}/tags/${encodeURIComponent(item.id)}/history`
      return apiFetch<{ items: AuditEvent[] }>(url, { signal })
    },
    retry: false,
  })
  if (!isAuthor && !isCandidate && !isPromotedAuthorTag) return null
  return <section className="content-tags-review-history"><Typography.Text strong>审核历史</Typography.Text>{query.isLoading ? <Typography.Text type="secondary">正在读取…</Typography.Text> : query.error ? <Typography.Text type="danger">审核历史读取失败</Typography.Text> : query.data?.items.length ? <div className="content-tags-history-list">{query.data.items.map(event => <div key={event.audit_id}><time>{event.created_at}</time><Tag>{event.old_status ?? '—'} → {event.new_status ?? event.action_type}</Tag><span>{event.action_type}</span>{event.review_note && <span>{event.review_note}</span>}</div>)}</div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无审核记录" />}</section>
}




