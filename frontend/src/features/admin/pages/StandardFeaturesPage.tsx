import { useMemo, useState } from 'react'
import { Button, Card, Col, Descriptions, Drawer, Empty, Form, Input, Modal, Popconfirm, Row, Select, Space, Statistic, Table, Tag, Tooltip, Typography, message } from 'antd'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiFetch } from '../../../shared/api/client'
import { AdminPageShell } from '../components/AdminPageShell'

type Tier1 = { tier1_id: string; name: string; description: string; review_status: string }
type Tier2 = { tier2_id: string; tier1_id: string; tier1_name: string; name: string; description: string; review_status: string; tier3_count: number }
type Tier3 = { standard_concept_id: string; name: string; description: string; dimension: string; subcategory: string; tier1_id: string; tier2_id: string; tier1_name: string; tier2_name: string; review_status: string; work_count: number; applicability_genres: string; source_type?: string }
type Candidate = { candidate_id: string; level: string; name: string; description: string; tier1_id?: string; tier2_id?: string; proposed_source: string; evidence_text: string; status: string }
type Taxonomy = { dimensions: Tier1[]; categories: Tier2[]; tags: Tier3[]; candidates: Candidate[]; counts: Record<string, number>; source_counts: Record<string, number> }
type SourceTag = { source_tag_id: number; work_pk: number; platform_work_id: string; title?: string; platform: string; genre: string; raw_tag: string; original_text: string; normalized_text?: string; chinese_char_count?: number; other_char_count?: number; character_count?: number; character_type?: string; candidate_level?: string; review_status?: string; source_type: string; ordinal: number; source_field: string; standard_concept_id?: string; mapped_tier2_id?: string; mapping_status?: string }
type Detail = { concept?: Record<string, unknown>; relation_count?: number; relations?: Record<string, unknown>[]; evidence?: Record<string, unknown>[]; review_logs?: Record<string, unknown>[] }
type FormValues = { name: string; description: string; tier1_id?: string; tier2_id?: string; applicability_genres?: string[] }

const post = <T,>(path: string, data: unknown) => apiFetch<T>(path, { method: 'POST', body: JSON.stringify(data) })
const put = <T,>(path: string, data: unknown) => apiFetch<T>(path, { method: 'PUT', body: JSON.stringify(data) })

export function StandardFeaturesPage({ section = 'taxonomy', embedded = false }: { section?: 'taxonomy' | 'platform'; embedded?: boolean }) {
  const client = useQueryClient()
  const [search, setSearch] = useState('')
  const [dimension, setDimension] = useState<string>()
  const [tier2Filter, setTier2Filter] = useState<string>()
  const [status, setStatus] = useState<string>()
  const [level, setLevel] = useState<string>()
  const [candidateSource, setCandidateSource] = useState<string>()
  const [modal, setModal] = useState<'tier2' | 'tier3' | 'edit2' | 'edit3' | 'editCandidate' | null>(null)
  const [editing, setEditing] = useState<Tier2 | Tier3 | null>(null)
  const [candidateEditing, setCandidateEditing] = useState<Candidate | null>(null)
  const [form] = Form.useForm<FormValues>()
  const sourceType = section === 'platform' ? 'platform_original_tag' : 'author_self_tag'
  const [sourcePlatform, setSourcePlatform] = useState('')
  const [sourceGenre, setSourceGenre] = useState('')
  const [sourceGender, setSourceGender] = useState('')
  const [sourceSearch, setSourceSearch] = useState('')
  const [mappingRow, setMappingRow] = useState<SourceTag | null>(null)
  const [mappingValue, setMappingValue] = useState<string>()
  const [expandedDimensions, setExpandedDimensions] = useState<Set<string>>(() => new Set())
  const taxonomy = useQuery({ queryKey: ['admin-tag-taxonomy'], queryFn: ({ signal }) => apiFetch<Taxonomy>('/api/v1/admin/tag-taxonomy', { signal }), retry: false })
  const sourceQuery = useQuery({ queryKey: ['admin-tag-sources', sourceType, sourcePlatform, sourceGenre, sourceGender, sourceSearch], queryFn: ({ signal }) => { const q = new URLSearchParams({ source_type: sourceType, limit: '5000' }); if (sourcePlatform) q.set('platform', sourcePlatform); if (sourceGenre) q.set('genre', sourceGenre); if (sourceGender) q.set('gender', sourceGender); if (sourceSearch) q.set('q', sourceSearch); return apiFetch<{ total: number; items: SourceTag[]; platforms: string[] }>(`/api/v1/admin/tag-taxonomy/sources?${q}`, { signal }) }, retry: false })
  const [selected, setSelected] = useState<Tier3 | null>(null)
  const detail = useQuery({ queryKey: ['admin-standard-feature-detail-v18', selected?.standard_concept_id], queryFn: ({ signal }) => apiFetch<Detail>(`/api/v1/admin/standard-features/${encodeURIComponent(selected!.standard_concept_id)}`, { signal }), enabled: Boolean(selected), retry: false })
  const refresh = () => client.invalidateQueries({ queryKey: ['admin-tag-taxonomy'] })
  const save = useMutation({ mutationFn: async (v: FormValues) => {
    if (modal === 'edit2' && editing) return put(`/api/v1/admin/tag-taxonomy/categories/${(editing as Tier2).tier2_id}`, v)
    if (modal === 'edit3' && editing) return put(`/api/v1/admin/tag-taxonomy/tags/${(editing as Tier3).standard_concept_id}`, v)
    return post('/api/v1/admin/tag-taxonomy/' + (modal === 'tier2' ? 'categories' : 'tags'), v)
  }, onSuccess: result => { const duplicate = (result as { duplicate_warning?: unknown } | undefined)?.duplicate_warning; if (duplicate) message.warning('发现同名分类或标签，请在审核前检查复用或重复；系统不会自动合并。'); else message.success(modal?.startsWith('edit') ? '已保存' : '已提交，等待审核'); setModal(null); setEditing(null); form.resetFields(); void refresh() }, onError: e => message.error(e instanceof Error ? e.message : '保存失败') })
  const review = useMutation({ mutationFn: ({ id, status: next }: { id: string; status: string }) => post(`/api/v1/admin/tag-taxonomy/candidates/${id}/review`, { status: next }), onSuccess: () => { message.success('审核状态已更新'); void refresh() }, onError: e => message.error(e instanceof Error ? e.message : '审核失败') })
  const remove = useMutation({ mutationFn: (path: string) => apiFetch(path, { method: 'DELETE' }), onSuccess: () => { message.success('已安全删除'); void refresh() }, onError: e => message.error(e instanceof Error ? e.message : '删除失败') })
  const mapSource = useMutation({ mutationFn: ({ row, id }: { row: SourceTag; id?: string }) => put(`/api/v1/admin/tag-taxonomy/sources/${row.source_tag_id}/mapping`, { tier2_id: null, standard_concept_id: id || null }), onSuccess: () => { message.success('映射已保存'); setMappingRow(null); setMappingValue(undefined); void client.invalidateQueries({ queryKey: ['admin-tag-sources'] }) }, onError: e => message.error(e instanceof Error ? e.message : '映射失败') })
  const saveCandidate = useMutation({ mutationFn: (v: FormValues) => put(`/api/v1/admin/tag-taxonomy/candidates/${candidateEditing!.candidate_id}`, { level: candidateEditing!.level, name: v.name, description: v.description ?? '', tier1_id: candidateEditing!.tier1_id ?? null, tier2_id: candidateEditing!.tier2_id ?? null, proposed_source: candidateEditing!.proposed_source, evidence_text: candidateEditing!.evidence_text ?? '', applicability_genres: v.applicability_genres ?? [] }), onSuccess: () => { message.success('候选已更新'); setModal(null); setCandidateEditing(null); void refresh() }, onError: e => message.error(e instanceof Error ? e.message : '保存失败') })
  const sourceCounts = taxonomy.data?.source_counts ?? {}
  const filtered = useMemo(() => {
    const q = search.trim().toLocaleLowerCase()
    return (taxonomy.data?.tags ?? []).filter(x => (!q || `${x.name} ${x.description} ${x.standard_concept_id}`.toLocaleLowerCase().includes(q)) && (!dimension || x.tier1_id === dimension) && (!tier2Filter || x.tier2_id === tier2Filter) && (!status || x.review_status === status) && (!level || level === 'tier3'))
  }, [taxonomy.data, search, dimension, tier2Filter, status, level])
  const candidateRows = (taxonomy.data?.candidates ?? []).filter(x => !status || x.status === status).filter(x => !level || x.level === level).filter(x => !candidateSource || x.proposed_source === candidateSource)

  const queryText = search.trim().toLocaleLowerCase()
  const taxonomyDimensions = (taxonomy.data?.dimensions ?? []).filter(item => !dimension || item.tier1_id === dimension)
  const sourceColumns = [
    { title: '来源类型', render: (_: unknown, row: SourceTag) => <Tag color={row.source_type === 'author_self_tag' ? 'green' : 'orange'}>{row.source_type === 'author_self_tag' ? '作者自标' : '平台原始'}</Tag> },
    { title: '原始表达', dataIndex: 'original_text' },
    { title: '标准映射', render: (_: unknown, row: SourceTag) => row.standard_concept_id || row.mapped_tier2_id || <Tag>未映射</Tag> },
    { title: '平台', dataIndex: 'platform' },
    { title: '作品', dataIndex: 'title' },
    { title: '原始题材', dataIndex: 'genre' },
    { title: '平台作品 ID', dataIndex: 'platform_work_id' },
    { title: '映射', render: (_: unknown, row: SourceTag) => <Button size="small" onClick={() => { setMappingRow(row); setMappingValue(row.standard_concept_id) }}>映射标准标签</Button> },
  ]

  return <AdminPageShell embedded={embedded} title={section === 'platform' ? '平台原始标签' : '新增标签与标准体系'} note={section === 'platform' ? '保留平台原始记录；映射操作只修改明确选择的来源记录。' : '固定六个一级分析维度；新增二级和三级标签经人工审核后进入正式体系。'} loading={taxonomy.isLoading} error={taxonomy.error} retry={() => void taxonomy.refetch()}>
    {taxonomy.data && <>
      {section === 'platform' ? <>
        <Row gutter={[12, 12]} style={{ marginBottom: 16 }}><Col xs={12} md={6}><Card><Statistic title="平台原始标签记录" value={sourceCounts.platform_original_tag ?? 0} /></Card></Col><Col xs={12} md={6}><Card><Statistic title="当前筛选记录" value={sourceQuery.data?.total ?? 0} /></Card></Col></Row>
        <Card title="平台原始分类与标签来源"><Space wrap style={{ marginBottom: 12 }}><Select value="platform_original_tag" disabled options={[{ value: 'platform_original_tag', label: '平台原始' }]} /><Select allowClear placeholder="平台" value={sourcePlatform || undefined} onChange={v => setSourcePlatform(v ?? '')} options={(sourceQuery.data?.platforms ?? []).map(x => ({ value: x, label: x }))} /><Select allowClear placeholder="性别" value={sourceGender || undefined} onChange={v => setSourceGender(v ?? '')} options={[{ value: 'male', label: '男频' }, { value: 'female', label: '女频' }, { value: 'unknown', label: '未知' }]} /><Input.Search allowClear placeholder="搜索原始标签、作品名称或作品 ID" value={sourceSearch} onChange={e => setSourceSearch(e.target.value)} style={{ width: 280 }} /><Select allowClear showSearch placeholder="原始题材" value={sourceGenre || undefined} onChange={v => setSourceGenre(v ?? '')} options={[...new Set((sourceQuery.data?.items ?? []).map(x => x.genre).filter(Boolean))].map(x => ({ value: x, label: x }))} /><Button onClick={() => { const q = new URLSearchParams({ source_type: 'platform_original_tag' }); if (sourcePlatform) q.set('platform', sourcePlatform); if (sourceGenre) q.set('genre', sourceGenre); if (sourceGender) q.set('gender', sourceGender); if (sourceSearch) q.set('q', sourceSearch); window.open(`/api/v1/admin/tag-taxonomy/sources/export.csv?${q}`, '_blank', 'noopener') }}>导出 CSV</Button><Button onClick={() => { const q = new URLSearchParams({ source_type: 'platform_original_tag' }); if (sourcePlatform) q.set('platform', sourcePlatform); if (sourceGenre) q.set('genre', sourceGenre); if (sourceGender) q.set('gender', sourceGender); if (sourceSearch) q.set('q', sourceSearch); window.open(`/api/v1/admin/tag-taxonomy/sources/export.xlsx?${q}`, '_blank', 'noopener') }}>导出 Excel</Button></Space>
          <Table<SourceTag> rowKey="source_tag_id" loading={sourceQuery.isLoading} dataSource={sourceQuery.data?.items ?? []} pagination={{ pageSize: 12, showTotal: total => `共 ${total} 条` }} columns={sourceColumns} expandable={{ expandedRowRender: row => <Descriptions size="small" column={2} bordered items={[{ key: 'original', label: '原始标签', children: row.raw_tag }, { key: 'work', label: '作品', children: `${row.title ?? '—'} · ${row.work_pk}` }, { key: 'platform', label: '平台作品 ID', children: row.platform_work_id }, { key: 'mapping', label: '映射状态', children: row.mapping_status ?? 'unmapped' }]} /> }} /></Card>
      </> : <>
        <Row gutter={[12, 12]} style={{ marginBottom: 16 }}>{[['一级维度', taxonomy.data.counts.tier1_count], ['二级分类', taxonomy.data.counts.tier2_count], ['三级标签', taxonomy.data.counts.concept_count], ['待审核', taxonomy.data.counts.pending_count], ['已发布', taxonomy.data.counts.published_count], ['作品关联', taxonomy.data.counts.relation_count]].map(([title, value]) => <Col xs={12} md={4} key={String(title)}><Card><Statistic title={title} value={value as number} /></Card></Col>)}</Row>
        <Card style={{ marginBottom: 16 }}><Space wrap>
          <Input.Search allowClear value={search} onChange={e => setSearch(e.target.value)} placeholder="搜索标签名称、描述、原始表达或 ID" style={{ width: 300 }} />
          <Select allowClear placeholder="一级维度" value={dimension} onChange={v => { setDimension(v); setTier2Filter(undefined) }} style={{ width: 180 }} options={taxonomy.data.dimensions.map(x => ({ value: x.tier1_id, label: x.name }))} />
          <Select allowClear placeholder="二级分类" value={tier2Filter} onChange={setTier2Filter} style={{ width: 200 }} options={taxonomy.data.categories.filter(x => !dimension || x.tier1_id === dimension).map(x => ({ value: x.tier2_id, label: x.name }))} />
          <Select allowClear placeholder="审核状态" value={status} onChange={setStatus} style={{ width: 140 }} options={[{ value: 'pending', label: '待审核' }, { value: 'approved', label: '已通过' }, { value: 'rejected', label: '已驳回' }]} />
          <Select allowClear placeholder="层级" value={level} onChange={setLevel} style={{ width: 130 }} options={[{ value: 'tier2', label: '二级分类' }, { value: 'tier3', label: '三级标签' }]} />
          <Select allowClear placeholder="候选来源" value={candidateSource} onChange={setCandidateSource} style={{ width: 160 }} options={[{ value: 'human', label: '人工提出' }, { value: 'ai_proposed_tag', label: 'AI 新增标签' }, { value: 'author_self_tag', label: '作者自标' }, { value: 'platform_original_tag', label: '平台原始标签' }]} />
          <Button type="primary" onClick={() => { form.resetFields(); setModal('tier2') }}>新增二级分类</Button>
          <Button onClick={() => { form.resetFields(); setModal('tier3') }}>新增三级标签</Button>
        </Space></Card>
        <Space direction="vertical" size={14} style={{ display: 'flex' }}>
          {taxonomyDimensions.map(d => {
            const categories = (taxonomy.data?.categories ?? []).filter(c => c.tier1_id === d.tier1_id && (!tier2Filter || c.tier2_id === tier2Filter) && (!status || c.review_status === status)).filter(c => {
              const tags = filtered.filter(t => t.tier2_id === c.tier2_id)
              const candidates = candidateRows.filter(x => x.tier2_id === c.tier2_id)
              return !queryText || queryText.includes(c.name.toLocaleLowerCase()) || tags.length > 0 || candidates.length > 0
            })
            const tier2Candidates = candidateRows.filter(x => x.level === 'tier2' && x.tier1_id === d.tier1_id)
            return <Card key={d.tier1_id} className="content-tag-dimension-card" title={<Space wrap><Typography.Text strong>{d.name}</Typography.Text><Tag>{(taxonomy.data?.categories ?? []).filter(c => c.tier1_id === d.tier1_id).length} 个二级分类</Tag><Tag>{(taxonomy.data?.tags ?? []).filter(t => t.tier1_id === d.tier1_id).length} 个三级标签</Tag><Tag color="gold">待审核 {tier2Candidates.filter(x => x.status === 'pending').length + candidateRows.filter(x => x.tier1_id === d.tier1_id && x.tier2_id).length + (taxonomy.data?.tags ?? []).filter(t => t.tier1_id === d.tier1_id && t.review_status === 'pending').length}</Tag></Space>} extra={<Space><Button size="small" onClick={() => { form.resetFields(); form.setFieldsValue({ tier1_id: d.tier1_id }); setModal('tier2') }}>新增二级分类</Button><Button type="link" onClick={() => setExpandedDimensions(current => { const next = new Set(current); if (next.has(d.tier1_id)) next.delete(d.tier1_id); else next.add(d.tier1_id); return next })}>{expandedDimensions.has(d.tier1_id) ? '折叠' : '展开'}</Button></Space>}>
              {expandedDimensions.has(d.tier1_id) ? <Space direction="vertical" size={14} style={{ display: 'flex' }}>
                {tier2Candidates.map(candidate => <Card key={candidate.candidate_id} size="small" title={<Space><Tag color="purple">新增二级候选</Tag><Typography.Text strong>{candidate.name}</Typography.Text><Tag color="gold">{candidate.status}</Tag></Space>} extra={candidate.status === 'pending' ? <Space><Button size="small" onClick={() => { setCandidateEditing(candidate); form.setFieldsValue({ name: candidate.name, description: candidate.description, applicability_genres: [] }); setModal('editCandidate') }}>编辑</Button><Button size="small" onClick={() => review.mutate({ id: candidate.candidate_id, status: 'approved' })}>通过</Button><Button size="small" danger onClick={() => review.mutate({ id: candidate.candidate_id, status: 'rejected' })}>驳回</Button></Space> : null}>{candidate.description || candidate.evidence_text || '暂无描述'}</Card>)}
                {categories.map(c => {
                  const tags = filtered.filter(t => t.tier2_id === c.tier2_id)
                  const candidates = candidateRows.filter(x => x.tier2_id === c.tier2_id)
                  return <Card key={c.tier2_id} size="small" className="content-tag-tier2-card" title={<Tooltip title={c.description || '暂无分类描述'}><Space wrap><Typography.Text strong>{c.name}</Typography.Text><Tag>{c.tier3_count} 个三级标签</Tag><Tag color={c.review_status === 'approved' ? 'green' : c.review_status === 'rejected' ? 'red' : 'gold'}>{c.review_status}</Tag></Space></Tooltip>} extra={<Space wrap><Button size="small" onClick={() => { setEditing(c); form.setFieldsValue({ name: c.name, description: c.description, tier1_id: c.tier1_id }); setModal('edit2') }}>编辑分类</Button><Button size="small" onClick={() => { form.resetFields(); form.setFieldsValue({ tier2_id: c.tier2_id }); setModal('tier3') }}>新增三级标签</Button><Popconfirm title="删除这个二级分类？" description="存在三级标签或待审候选时系统会拒绝删除。" onConfirm={() => remove.mutate(`/api/v1/admin/tag-taxonomy/categories/${c.tier2_id}`)}><Button size="small" danger>删除</Button></Popconfirm></Space>}>
                    <Space direction="vertical" size={8} style={{ display: 'flex' }}>
                      {tags.map(t => <div className="content-tag-tier3-row" key={t.standard_concept_id}><Space wrap><Tag color={t.source_type === 'author_self_tag' ? 'green' : t.source_type === 'platform_original_tag' ? 'orange' : 'blue'}>{t.source_type === 'author_self_tag' ? '作者自标来源' : t.source_type === 'platform_original_tag' ? '平台原始来源' : '正式标签'}</Tag><Typography.Text className="content-tag-tier3-name">{t.name}</Typography.Text><Tag color={t.review_status === 'approved' ? 'green' : t.review_status === 'rejected' ? 'red' : 'gold'}>{t.review_status}</Tag><Typography.Text type="secondary">{t.work_count} 部作品</Typography.Text><Button size="small" onClick={() => { setEditing(t); form.setFieldsValue({ name: t.name, description: t.description, applicability_genres: JSON.parse(t.applicability_genres || '[]') }); setModal('edit3') }}>编辑</Button><Button size="small" onClick={() => setSelected(t)}>详情</Button><Popconfirm title="删除这个三级标签？" description="已有作品关联时系统会拒绝删除。" onConfirm={() => remove.mutate(`/api/v1/admin/tag-taxonomy/tags/${t.standard_concept_id}`)}><Button size="small" danger>删除</Button></Popconfirm></Space></div>)}
                      {candidates.map(candidate => <div className="content-tag-tier3-row" key={candidate.candidate_id}><Space wrap><Tag color="purple">新增候选</Tag><Typography.Text className="content-tag-tier3-name">{candidate.name}</Typography.Text><Tag color="gold">{candidate.status}</Tag><Typography.Text type="secondary">{candidate.description || candidate.evidence_text || '待人工审核'}</Typography.Text>{candidate.status === 'pending' && <><Button size="small" onClick={() => { setCandidateEditing(candidate); form.setFieldsValue({ name: candidate.name, description: candidate.description, applicability_genres: [] }); setModal('editCandidate') }}>编辑</Button><Button size="small" onClick={() => review.mutate({ id: candidate.candidate_id, status: 'approved' })}>通过</Button><Button size="small" danger onClick={() => review.mutate({ id: candidate.candidate_id, status: 'rejected' })}>驳回</Button></>}</Space></div>)}
                      {!tags.length && !candidates.length && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="当前筛选下没有三级标签" />}
                    </Space>
                  </Card>
                })}
              </Space> : <Typography.Text type="secondary">此一级维度已折叠</Typography.Text>}
            </Card>
          })}
        </Space>
        <Card title={`待归类候选（${candidateRows.filter(x => !x.tier1_id && !x.tier2_id).length}）`} style={{ marginTop: 16 }}>
          <Table<Candidate> size="small" rowKey="candidate_id" dataSource={candidateRows.filter(x => !x.tier1_id && !x.tier2_id)} pagination={{ pageSize: 8 }} columns={[{ title: '候选名称', dataIndex: 'name' }, { title: '说明 / 证据', render: (_, row) => row.evidence_text || row.description || '—' }, { title: '层级', dataIndex: 'level' }, { title: '来源', dataIndex: 'proposed_source', render: value => <Tag color="purple">{value}</Tag> }, { title: '审核状态', dataIndex: 'status' }, { title: '操作', render: (_, row) => row.status === 'pending' ? <Space><Button size="small" onClick={() => { setCandidateEditing(row); form.setFieldsValue({ name: row.name, description: row.description, applicability_genres: [] }); setModal('editCandidate') }}>编辑</Button><Button size="small" onClick={() => review.mutate({ id: row.candidate_id, status: 'approved' })}>通过</Button><Button size="small" danger onClick={() => review.mutate({ id: row.candidate_id, status: 'rejected' })}>驳回</Button></Space> : row.status }]} locale={{ emptyText: '暂无未归类候选' }} />
        </Card>
      </>}
    </>}
    <Modal title="平台原始标签映射" open={Boolean(mappingRow)} confirmLoading={mapSource.isPending} onCancel={() => { setMappingRow(null); setMappingValue(undefined) }} onOk={() => mappingRow && mapSource.mutate({ row: mappingRow, id: mappingValue })}><Typography.Paragraph>原始平台标签仍保存在来源表中；此操作只维护其与已审核标准三级标签的映射。</Typography.Paragraph><Select allowClear showSearch optionFilterProp="label" placeholder="选择已审核的标准三级标签" value={mappingValue} onChange={setMappingValue} style={{ width: '100%' }} options={(taxonomy.data?.tags ?? []).filter(x => x.review_status === 'approved').map(x => ({ value: x.standard_concept_id, label: `${x.tier1_name} / ${x.tier2_name} / ${x.name}` }))} /></Modal>
    <Modal title={modal === 'tier2' ? '新增二级分类（待审核）' : modal === 'tier3' ? '新增三级标签（待审核）' : modal === 'edit2' ? '编辑二级分类' : modal === 'editCandidate' ? '编辑审核候选' : '编辑三级标签'} open={Boolean(modal)} confirmLoading={save.isPending || saveCandidate.isPending} onCancel={() => { setModal(null); setCandidateEditing(null) }} onOk={() => void form.submit()} destroyOnHidden>
      <Form form={form} layout="vertical" onFinish={v => modal === 'editCandidate' ? saveCandidate.mutate(v) : save.mutate(v)}><Form.Item name="name" label="名称" rules={[{ required: true, whitespace: true, message: '请输入名称' }, { max: 120 }]}><Input /></Form.Item><Form.Item name="description" label="描述"><Input.TextArea rows={3} maxLength={1000} showCount /></Form.Item>
        {(modal === 'tier2' || modal === 'edit2') && <Form.Item name="tier1_id" label="一级维度" rules={[{ required: true }]}><Select disabled={modal === 'edit2'} options={taxonomy.data?.dimensions.map(x => ({ value: x.tier1_id, label: x.name }))} /></Form.Item>}
        {modal === 'tier3' && <Form.Item name="tier2_id" label="所属二级分类" rules={[{ required: true }]}><Select showSearch optionFilterProp="label" options={taxonomy.data?.categories.filter(x => x.review_status === 'approved').map(x => ({ value: x.tier2_id, label: `${x.tier1_name} / ${x.name}` }))} /></Form.Item>}
        {(modal === 'tier3' || modal === 'edit3' || modal === 'editCandidate') && <Form.Item name="applicability_genres" label="适用题材（可选）"><Select mode="tags" tokenSeparators={[',','，']} placeholder="输入后回车，可填写多个题材" /></Form.Item>}
      </Form><Typography.Text type="secondary">新增项目先进入待审核；通过后才进入正式分类。相似名称仅提示人工检查，不自动合并。</Typography.Text>
    </Modal>
    <Drawer title={selected?.name} width={820} open={Boolean(selected)} onClose={() => setSelected(null)}>{detail.data && <><Descriptions bordered column={1} size="small" items={[{ key: 'path', label: '分类路径', children: `${selected?.tier1_name} / ${selected?.tier2_name} / ${selected?.name}` }, { key: 'id', label: '标签 ID', children: selected?.standard_concept_id }, { key: 'coverage', label: '作品关联数', children: selected?.work_count }]} /><Typography.Title level={5}>关联作品与审核信息</Typography.Title><Table rowKey="relation_id" dataSource={detail.data.relations ?? []} pagination={{ pageSize: 8 }} scroll={{ x: 700 }} columns={[{ title: '作品', dataIndex: 'title' }, { title: '平台', dataIndex: 'platform' }, { title: '审核状态', dataIndex: 'judgment_status' }]} /><Typography.Title level={5}>证据</Typography.Title><pre className="admin-json-detail">{JSON.stringify(detail.data.evidence ?? [], null, 2)}</pre><Typography.Title level={5}>审核记录</Typography.Title><pre className="admin-json-detail">{JSON.stringify(detail.data.review_logs ?? [], null, 2)}</pre></>}</Drawer>
  </AdminPageShell>
}
