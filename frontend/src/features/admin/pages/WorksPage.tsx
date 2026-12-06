import { useEffect, useMemo, useState } from 'react'
import { Alert, Button, Card, Collapse, DatePicker, Descriptions, Drawer, Empty, Input, InputNumber, Select, Space, Statistic, Table, Tabs, Tag, Typography, message } from 'antd'
import type { TableColumnsType, TablePaginationConfig } from 'antd'
import { useQuery } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import dayjs, { type Dayjs } from 'dayjs'
import { AdminPageShell } from '../components/AdminPageShell'
import { apiFetch } from '../../../shared/api/client'
import type { AdminRow } from '../types/admin'
import { useAdminChannel } from '../channelStore'

type WorkFilters = { q?: string; title?: string; author?: string; work_id?: string; platform?: string; channel?: string; genre?: string; unified_subcategory_id?: string; original_category?: string; serial_status?: string; word_min?: number; word_max?: number; classification_status?: string; relation_type?: string; board_name?: string; board_type?: string; rank_min?: number; rank_max?: number; captured_from?: string; captured_to?: string; imported_from?: string; imported_to?: string; has_board?: string; tag?: string; original_tag?: string; standard_dimension?: string; standard_feature?: string; feature_status?: string; quality?: string }
type Catalog = { items: AdminRow[]; total: number; page: number; page_size: number; page_count: number; stats: { total: number; male: number; female: number; unknown: number; platforms: Record<string, number> } }
type WorkOptions = { platforms: Array<{ platform: string; work_count: number }>; male_genres: string[]; female_genres: string[]; categories: Array<{ channel: string; category_l1: string; category_l2: string }>; original_categories: Array<{ platform: string; channel: string; original_category: string; work_count: number }>; original_tags: string[]; serial_statuses: string[]; board_names: string[]; board_types: string[]; board_periods: string[]; statuses: string[]; relation_types: string[]; standard_dimensions: string[]; standard_features: string[]; feature_statuses: string[] }
type Categories = { genres: string[]; items: Array<{ unified_subcategory_id: string; genre: string; display_name: string }> }
type WorkDetail = AdminRow & { rank_history?: AdminRow[]; source_records?: AdminRow[]; standard_features?: AdminRow[]; classification?: Record<string, unknown>; category_mapping?: Record<string, unknown> }
const platformLabels: Record<string, string> = { fanqie: '番茄小说', qidian: '起点中文网', qimao: '七猫小说', jjwxc: '晋江文学城' }
const channelLabels: Record<string, string> = { male: '男频', female: '女频', unknown: '未知' }
const qualityOptions = [
  ['missing_author', '缺少作者'], ['missing_id', '缺少作品 ID'], ['missing_title', '缺少作品名称'], ['missing_url', '缺少作品链接'],
  ['missing_description', '缺少简介'], ['missing_category', '缺少统一分类'], ['missing_word_count', '缺少字数'], ['missing_board', '缺少榜单记录'],
  ['duplicate_identity', '重复平台作品身份'], ['rank_anomaly', '榜单记录字段异常'], ['word_count_anomaly', '字数格式异常'],
  ['classification_conflict', '频道冲突待复核'], ['classification_review', '分类审核异常'],
]
const display = (value: unknown) => value === null || value === undefined || value === '' ? '暂无数据' : String(value)

export function WorksPage() {
  const adminChannel = useAdminChannel()
  const [searchParams] = useSearchParams()
  const initialFilters: WorkFilters = {
    tag: searchParams.get('tag') || undefined,
    platform: searchParams.get('platform') || undefined,
    channel: searchParams.get('channel') || adminChannel,
  }
  const [draft, setDraft] = useState<WorkFilters>(initialFilters)
  const [applied, setApplied] = useState<WorkFilters>(initialFilters)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)
  const [sortBy, setSortBy] = useState('title')
  const [sortOrder, setSortOrder] = useState<'ascend' | 'descend'>('ascend')
  const [selected, setSelected] = useState<AdminRow | null>(null)
  const [exporting, setExporting] = useState(false)
  const [granularity, setGranularity] = useState<'work' | 'rank_detail'>('work')
  useEffect(() => {
    setDraft(current => ({ ...current, channel: adminChannel, genre: undefined, unified_subcategory_id: undefined }))
    setApplied(current => ({ ...current, channel: adminChannel, genre: undefined, unified_subcategory_id: undefined }))
    setPage(1)
  }, [adminChannel])
  const activeChannel = draft.channel === 'male' || draft.channel === 'female' ? draft.channel : 'male'
  const options = useQuery({ queryKey: ['admin-work-filter-options'], queryFn: ({ signal }) => apiFetch<WorkOptions>('/api/v1/admin/works/options', { signal }), retry: false })
  const categories = useQuery({ queryKey: ['admin-work-categories', activeChannel], queryFn: ({ signal }) => apiFetch<Categories>(`/api/v1/writing/categories?channel=${activeChannel}&include_unmapped=true`, { signal }), retry: false })
  const queryParams = useMemo(() => {
    const params = new URLSearchParams({ page: String(page), page_size: String(pageSize), sort_by: sortBy, sort_order: sortOrder })
    Object.entries(applied).forEach(([key, value]) => { if (value !== undefined && value !== null && value !== '') params.set(key, String(value)) })
    return params.toString()
  }, [applied, page, pageSize, sortBy, sortOrder])
  const query = useQuery({ queryKey: ['admin-works-v15b', queryParams], queryFn: ({ signal }) => apiFetch<Catalog>(`/api/v1/classification/work-catalog?${queryParams}`, { signal }), retry: false })
  const detail = useQuery({ queryKey: ['admin-work-detail-v15b', selected?.work_pk], queryFn: ({ signal }) => apiFetch<WorkDetail>(`/api/v1/classification/work-catalog/${selected?.work_pk}`, { signal }), enabled: Boolean(selected), retry: false })
  const setFilter = <K extends keyof WorkFilters>(key: K, value: WorkFilters[K]) => setDraft(prev => ({ ...prev, [key]: value }))
  const applyFilters = () => { setPage(1); setApplied({ ...draft }) }
  const clearFilters = () => { setDraft({ channel: adminChannel }); setApplied({ channel: adminChannel }); setPage(1) }
  const removeFilter = (key: keyof WorkFilters) => { const next = { ...draft }; delete next[key]; setDraft(next); setApplied(next); setPage(1) }
  const subcategoryOptions = categories.data?.items.filter(item => !draft.genre || item.genre === draft.genre).map(item => ({ value: item.unified_subcategory_id, label: `${item.display_name} · ${item.unified_subcategory_id}` })) ?? []
  const rawCategoryOptions = options.data?.original_categories.filter(item => (!draft.platform || item.platform === draft.platform) && (!draft.channel || item.channel === draft.channel)).map(item => ({ value: item.original_category, label: `${item.original_category} (${item.work_count})` })) ?? []
  const updateDates = (dates: [Dayjs | null, Dayjs | null] | null) => { setFilter('captured_from', dates?.[0]?.format('YYYY-MM-DD')); setFilter('captured_to', dates?.[1]?.format('YYYY-MM-DD')) }
  const updateImportDates = (dates: [Dayjs | null, Dayjs | null] | null) => { setFilter('imported_from', dates?.[0]?.format('YYYY-MM-DD')); setFilter('imported_to', dates?.[1]?.format('YYYY-MM-DD')) }
  const exportFiltered = async () => {
    setExporting(true)
    try {
      const response = await fetch('/api/v1/admin/works/export.csv', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ filters: applied, granularity }) })
      if (!response.ok) throw new Error(`HTTP ${response.status}: ${await response.text()}`)
      const blob = await response.blob(); const url = URL.createObjectURL(blob); const link = document.createElement('a'); link.href = url; link.download = granularity === 'work' ? 'novelscope_works.csv' : 'novelscope_rank_history.csv'; link.click(); URL.revokeObjectURL(url)
      message.success(`已导出 ${response.headers.get('X-Export-Row-Count') ?? ''} 行${granularity === 'work' ? '作品' : '榜单记录'}`)
    } catch (e) { message.error(e instanceof Error ? e.message : '导出失败') } finally { setExporting(false) }
  }
  const onTableChange = (pagination: TablePaginationConfig, _filters: unknown, sorter: unknown) => {
    setPage(pagination.current ?? 1); setPageSize(pagination.pageSize ?? 20)
    const sort = Array.isArray(sorter) ? sorter[0] : sorter as { field?: string; order?: 'ascend' | 'descend' | null }
    if (sort?.order) { const fieldMap: Record<string, string> = { title: 'title', author: 'author', platform_name: 'platform', platform_work_id: 'work_id', word_count: 'word_count', updated_at: 'updated_at', latest_rank_position: 'latest_rank' }; setSortBy(fieldMap[String(sort.field)] ?? 'title'); setSortOrder(sort.order) }
  }
  const workColumns: TableColumnsType<AdminRow> = [
    { title: '作品名称', dataIndex: 'title', key: 'title', width: 260, ellipsis: true, sorter: true, sortOrder: sortBy === 'title' ? sortOrder : null, render: (v, r) => <Button type="link" className="work-title-link" onClick={() => setSelected(r)}>{display(v)}</Button> },
    { title: '作者', dataIndex: 'author', key: 'author', width: 150, ellipsis: true, sorter: true, sortOrder: sortBy === 'author' ? sortOrder : null },
    { title: '平台', dataIndex: 'platform', key: 'platform', width: 130, sorter: true, sortOrder: sortBy === 'platform' ? sortOrder : null, render: v => platformLabels[String(v)] ?? display(v) },
    { title: '频道', dataIndex: 'channel', width: 90, render: v => channelLabels[String(v)] ?? '未知' },
    { title: '统一题材', dataIndex: 'unified_genre', width: 150, ellipsis: true },
    { title: '统一细分类', dataIndex: 'unified_subcategory', width: 170, ellipsis: true },
    { title: '原始分类', dataIndex: 'original_category', width: 160, ellipsis: true },
    { title: '作品 ID', dataIndex: 'platform_work_id', key: 'platform_work_id', width: 190, ellipsis: true, sorter: true, sortOrder: sortBy === 'work_id' ? sortOrder : null },
    { title: '字数', dataIndex: 'word_count', key: 'word_count', width: 110, sorter: true, sortOrder: sortBy === 'word_count' ? sortOrder : null },
    { title: '连载状态', dataIndex: 'serial_status', width: 110 },
    { title: '分类审核状态', dataIndex: 'classification_status', width: 150, render: v => display(v) },
    { title: '最新榜单排名', dataIndex: 'latest_rank_position', key: 'latest_rank_position', width: 120, sorter: true, sortOrder: sortBy === 'latest_rank' ? sortOrder : null },
    { title: '最新采集时间', dataIndex: 'latest_rank_captured_at', key: 'updated_at', width: 175, sorter: true, sortOrder: sortBy === 'updated_at' ? sortOrder : null },
    { title: '操作', key: 'action', fixed: 'right', width: 90, render: (_, r) => <Button type="link" onClick={() => setSelected(r)}>详情</Button> },
  ]
  const detailData = detail.data
  const filtersSummary = Object.entries(applied).filter(([, v]) => v !== undefined && v !== '').map(([key, value]) => ({ key, value: String(value) }))
  const genreValues = activeChannel === 'male' ? options.data?.male_genres ?? [] : options.data?.female_genres ?? []
  return <AdminPageShell title="作品数据库" note="按平台作品身份唯一展示作品主体；榜单 appearance 通过关联筛选和详情历史单独呈现。" loading={query.isLoading || options.isLoading} error={query.error ?? options.error} retry={() => { void query.refetch(); void options.refetch() }}>
    {query.data && <>
      <Space wrap style={{ display: 'flex', marginBottom: 16 }}>
        {[['作品总数', query.data.stats.total], ['男频作品', query.data.stats.male], ['女频作品', query.data.stats.female], ['未知频道', query.data.stats.unknown], ...Object.entries(query.data.stats.platforms).map(([p, n]) => [platformLabels[p] ?? p, n] as [string, number])].map(([label, value]) => <Card key={String(label)} size="small" style={{ minWidth: 145 }}><Statistic title={String(label)} value={Number(value)} /></Card>)}
      </Space>
      <Card title="基础筛选" style={{ marginBottom: 16 }}>
        <Space wrap style={{ display: 'flex', marginBottom: 12 }}><Input allowClear placeholder="作品名称" value={draft.title} onChange={e => setFilter('title', e.target.value || undefined)} style={{ width: 210 }} /><Input allowClear placeholder="作者" value={draft.author} onChange={e => setFilter('author', e.target.value || undefined)} style={{ width: 180 }} /><Input allowClear placeholder="作品 ID（按字符串搜索）" value={draft.work_id} onChange={e => setFilter('work_id', e.target.value || undefined)} style={{ width: 230 }} /><Select allowClear placeholder="平台" value={draft.platform} onChange={v => { setFilter('platform', v); setFilter('original_category', undefined) }} options={Object.entries(platformLabels).map(([value, label]) => ({ value, label }))} style={{ width: 170 }} /><Select allowClear placeholder="频道" value={draft.channel} onChange={v => { setFilter('channel', v); setFilter('genre', undefined); setFilter('unified_subcategory_id', undefined) }} options={[{ value: 'male', label: '男频' }, { value: 'female', label: '女频' }, { value: 'unknown', label: '未知' }]} style={{ width: 130 }} /><Select allowClear placeholder="原始分类" value={draft.original_category} onChange={v => setFilter('original_category', v)} options={rawCategoryOptions} showSearch optionFilterProp="label" style={{ width: 220 }} /></Space>
        <Space wrap style={{ display: 'flex' }}><Select allowClear disabled={draft.channel === 'unknown'} placeholder="统一一级题材" value={draft.genre} onChange={v => { setFilter('genre', v); setFilter('unified_subcategory_id', undefined) }} options={genreValues.map(v => ({ value: v, label: v }))} showSearch optionFilterProp="label" style={{ width: 220 }} /><Select allowClear disabled={draft.channel === 'unknown'} placeholder="统一细分类（稳定 ID）" value={draft.unified_subcategory_id} onChange={v => setFilter('unified_subcategory_id', v)} options={subcategoryOptions} showSearch optionFilterProp="label" style={{ width: 280 }} /><Select allowClear disabled={draft.channel !== 'female'} placeholder="女频关系类型" value={draft.relation_type} onChange={v => setFilter('relation_type', v)} options={(options.data?.relation_types ?? []).map(v => ({ value: v, label: v }))} style={{ width: 170 }} /><Select allowClear placeholder="分类审核状态" value={draft.classification_status} onChange={v => setFilter('classification_status', v)} options={(options.data?.statuses ?? []).map(v => ({ value: v, label: v }))} showSearch optionFilterProp="label" style={{ width: 210 }} /><Select allowClear placeholder="连载状态" value={draft.serial_status} onChange={v => setFilter('serial_status', v)} options={(options.data?.serial_statuses ?? []).map(v => ({ value: v, label: v }))} style={{ width: 150 }} /><InputNumber min={0} placeholder="最小字数" value={draft.word_min} onChange={v => setFilter('word_min', typeof v === 'number' ? v : undefined)} /><InputNumber min={0} placeholder="最大字数" value={draft.word_max} onChange={v => setFilter('word_max', typeof v === 'number' ? v : undefined)} /></Space>
      </Card>
      <Collapse style={{ marginBottom: 16 }} items={[{ key: 'advanced', label: '榜单、标签与质量高级筛选', children: <Space direction="vertical" size={16} style={{ width: '100%' }}>
        <Space wrap><Select allowClear placeholder="榜单名称" value={draft.board_name} onChange={v => setFilter('board_name', v)} options={(options.data?.board_names ?? []).map(v => ({ value: v, label: v }))} showSearch optionFilterProp="label" style={{ width: 250 }} /><Select allowClear placeholder="榜单类型" value={draft.board_type} onChange={v => setFilter('board_type', v)} options={(options.data?.board_types ?? []).map(v => ({ value: v, label: v }))} style={{ width: 180 }} /><InputNumber min={1} placeholder="最低排名" value={draft.rank_min} onChange={v => setFilter('rank_min', typeof v === 'number' ? v : undefined)} /><InputNumber min={1} placeholder="最高排名" value={draft.rank_max} onChange={v => setFilter('rank_max', typeof v === 'number' ? v : undefined)} /><DatePicker.RangePicker value={draft.captured_from && draft.captured_to ? [dayjs(draft.captured_from), dayjs(draft.captured_to)] : null} onChange={updateDates} placeholder={['榜单日期起', '榜单日期止']} /><DatePicker.RangePicker value={draft.imported_from && draft.imported_to ? [dayjs(draft.imported_from), dayjs(draft.imported_to)] : null} onChange={updateImportDates} placeholder={['首次采集起', '首次采集止']} /></Space>
        <Space wrap><Select allowClear placeholder="是否进入过榜单" value={draft.has_board} onChange={v => setFilter('has_board', v)} options={[{ value: 'yes', label: '有榜单记录' }, { value: 'no', label: '无榜单记录' }]} style={{ width: 180 }} /><Input allowClear placeholder="原始标签关键词" value={draft.tag} onChange={e => setFilter('tag', e.target.value || undefined)} style={{ width: 220 }} /><Select allowClear placeholder="精确原始标签" value={draft.original_tag} onChange={v => setFilter('original_tag', v)} options={(options.data?.original_tags ?? []).map(v => ({ value: v, label: v }))} showSearch optionFilterProp="label" style={{ width: 220 }} /><Select allowClear placeholder="标准特征维度" value={draft.standard_dimension} onChange={v => setFilter('standard_dimension', v)} options={(options.data?.standard_dimensions ?? []).map(v => ({ value: v, label: v }))} showSearch optionFilterProp="label" style={{ width: 210 }} /><Select allowClear placeholder="标准特征" value={draft.standard_feature} onChange={v => setFilter('standard_feature', v)} options={(options.data?.standard_features ?? []).map(v => ({ value: v, label: v }))} showSearch optionFilterProp="label" style={{ width: 240 }} /><Select allowClear placeholder="特征审核状态" value={draft.feature_status} onChange={v => setFilter('feature_status', v)} options={(options.data?.feature_statuses ?? []).map(v => ({ value: v, label: v }))} style={{ width: 180 }} /><Select allowClear placeholder="数据质量检查" value={draft.quality} onChange={v => setFilter('quality', v)} options={qualityOptions.map(([value, label]) => ({ value, label }))} style={{ width: 200 }} /></Space>
      </Space> }]} />
      <Space wrap style={{ display: 'flex', marginBottom: 12 }}><Button type="primary" onClick={applyFilters}>应用筛选</Button><Button onClick={clearFilters}>清空筛选</Button><Select value={granularity} onChange={setGranularity} options={[{ value: 'work', label: '唯一作品导出' }, { value: 'rank_detail', label: '作品与榜单明细导出' }]} style={{ width: 230 }} /><Button loading={exporting} onClick={() => void exportFiltered()}>导出当前筛选 CSV</Button><Typography.Text type="secondary">筛选结果：{query.data.total} 部作品</Typography.Text></Space>
      {filtersSummary.length > 0 && <Space wrap style={{ display: 'flex', marginBottom: 12 }}>{filtersSummary.map(({ key, value }) => <Tag key={key} closable onClose={e => { e.preventDefault(); removeFilter(key as keyof WorkFilters) }}>{key}: {value}</Tag>)}</Space>}
      {applied.quality && <Alert type="warning" showIcon message="数据质量视图仅供只读检查；不会在此页面修改、合并或删除作品数据。" style={{ marginBottom: 12 }} />}
      <Card title="作品记录" extra={<Typography.Text type="secondary">一行代表一个平台作品身份；命中多条榜单记录仍只显示一次。</Typography.Text>}><Table rowKey="work_pk" dataSource={query.data.items} columns={workColumns} loading={query.isFetching} onChange={onTableChange} pagination={{ current: page, pageSize, total: query.data.total, showSizeChanger: true, pageSizeOptions: [20, 50, 100], showTotal: n => `共 ${n} 部作品` }} scroll={{ x: 1900 }} /></Card>
      <Drawer title={display(detailData?.title ?? selected?.title)} open={Boolean(selected)} onClose={() => setSelected(null)} width={1000}>
        {detail.isLoading ? <Typography.Text>正在读取作品详情…</Typography.Text> : detailData ? <Tabs items={[
          { key: 'basic', label: '基础与分类', children: <><Descriptions bordered column={2} size="small">{[['作者',detailData.author],['平台',detailData.platform_name],['平台作品 ID',detailData.platform_work_id],['作品链接',detailData.work_url],['频道',channelLabels[String(detailData.channel)]],['统一一级题材',detailData.male_genre ?? detailData.female_genre],['统一细分类',detailData.category_mapping?.display_name ?? detailData.classification?.unified_category_l2 ?? detailData.classification?.unified_category_l1],['细分类 ID',detailData.category_mapping?.unified_subcategory_id],['分类映射状态',detailData.category_mapping?.mapping_status],['映射版本',detailData.category_mapping?.mapping_version],['原始分类',detailData.original_category],['字数',detailData.word_count],['连载状态',detailData.serial_status],['首次采集',detailData.first_imported_at],['最近更新',detailData.updated_at],['分类状态',detailData.classification?.classification_status]].map(([label,value]) => <Descriptions.Item key={String(label)} label={String(label)}>{display(value)}</Descriptions.Item>)}</Descriptions><Typography.Title level={5}>作品简介</Typography.Title><Typography.Paragraph style={{ whiteSpace: 'pre-wrap' }}>{display(detailData.description)}</Typography.Paragraph></> },
          { key: 'tags', label: `原始标签 (${Array.isArray(detailData.original_tags) ? detailData.original_tags.length : display(detailData.original_tags) === '暂无数据' ? 0 : 1})`, children: <Typography.Paragraph style={{ whiteSpace: 'pre-wrap' }}>{display(detailData.original_tags)}</Typography.Paragraph> },
          { key: 'features', label: `标准内容特征 (${detailData.standard_features?.length ?? 0})`, children: detailData.standard_features?.length ? <Table rowKey="feature_id" dataSource={detailData.standard_features} pagination={false} scroll={{ x: 800 }} columns={[{ title: '标准概念', dataIndex: 'standard_concept' },{ title: '维度一', dataIndex: 'dimension_l1' },{ title: '维度二', dataIndex: 'dimension_l2' },{ title: '特征 ID', dataIndex: 'feature_id' },{ title: '状态', dataIndex: 'judgment_status' },{ title: '来源字段', dataIndex: 'source_field' },{ title: '匹配方式', dataIndex: 'match_method' },{ title: '证据', dataIndex: 'evidence' }]} /> : <Empty description="没有已保存的标准特征关联" /> },
          { key: 'ranks', label: `榜单历史 (${detailData.rank_history?.length ?? 0})`, children: <Table rowKey="rank_appearance_id" dataSource={detailData.rank_history ?? []} pagination={{ pageSize: 10 }} scroll={{ x: 1050 }} columns={[{ title: '榜单名称', dataIndex: 'board_name' },{ title: '类型', dataIndex: 'board_type' },{ title: '榜单日期', dataIndex: 'captured_at' },{ title: '排名', dataIndex: 'rank_position' },{ title: '业务分类', dataIndex: 'rank_category' },{ title: '范围', dataIndex: 'rank_scope' },{ title: '字数', dataIndex: 'word_count' },{ title: '批次', dataIndex: 'batch_id' }]} /> },
          { key: 'source', label: `采集来源 (${detailData.source_records?.length ?? 0})`, children: <Table rowKey="appearance_id" dataSource={detailData.source_records ?? []} pagination={{ pageSize: 5 }} scroll={{ x: 950 }} columns={[{ title: '外部批次', dataIndex: 'import_id' },{ title: '文件', dataIndex: 'file_name' },{ title: '采集时间', dataIndex: 'imported_at' },{ title: '源行号', dataIndex: 'source_row' },{ title: '原始记录', dataIndex: 'raw_json', render: v => <pre style={{ maxWidth: 560, whiteSpace: 'pre-wrap' }}>{JSON.stringify(v,null,2)}</pre> }]} /> },
        ]} /> : <Empty description="无法读取该作品详情" />}
      </Drawer>
    </>}
  </AdminPageShell>
}
