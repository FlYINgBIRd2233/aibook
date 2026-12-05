import { useMemo, useState } from 'react'
import { Alert, Button, Card, Descriptions, Drawer, Empty, Modal, Select, Space, Statistic, Table, Tag, Typography, message } from 'antd'
import type { TableColumnsType } from 'antd'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ApiError, apiFetch } from '../../../shared/api/client'
import { AdminPageShell } from '../components/AdminPageShell'
import { AdminSearch } from '../components/AdminSearch'
import type { MappingData, MappingGroup } from '../types/admin'
const platforms: Record<string, string> = { fanqie: '番茄小说', qidian: '起点中文网', qimao: '七猫小说', jjwxc: '晋江文学城' }
type Source = { genre: string | null; platform: string; original_category: string; sample_size: number; mapping_status: string; unmapped_reason?: string }
type Coverage = { categories: Array<{ genre: string | null; platform: string; original_category: string; mapping_status: string; work_count: number; mapped_work_count?: number; has_current_sample?: boolean }>; category_count: number; mapped_count: number; passthrough_count: number; unmapped_count: number; topic_pending_count: number; configured_rule_count: number; configured_rules_with_current_samples: number; configured_rules_without_current_samples: number; observed_category_count: number; unique_work_coverage: number; mapped_unique_work_coverage: number }
type Row = { key: string; channel: 'male' | 'female'; platform: string; genre: string | null; original_category: string; sample_size: number; display_name?: string; unified_subcategory_id?: string; mapping_status: string; group?: MappingGroup }
type Categories = { channel: string; mapping_version: string; genres: string[]; items: Array<{ channel: string; genre: string; unified_subcategory_id: string; display_name: string; mapping_status: string }>; unmapped_source_categories: Source[]; source_mapping_summary?: { configured_source_rule_count: number; configured_mapped_rule_count: number; configured_passthrough_rule_count: number; observed_configured_category_count: number; observed_mapped_category_count: number; observed_passthrough_category_count: number; observed_unconfigured_category_count: number; topic_pending_category_count: number; configured_rules_without_current_sample_count: number; unique_configured_work_count: number }; source_data_status?: string; source_data_error?: string | null }
type Catalog = { male?: { pending?: number }; female?: { pending?: number } }
const channelLabel = (value: string) => value === 'male' ? '男频' : value === 'female' ? '女频' : '未知'
const mappingStatusLabel = (status: string) => status === 'mapped' || status === 'unmapped_passthrough' ? '\u5df2\u914d\u7f6e\u6620\u5c04' : status === 'topic_pending' ? '\u9898\u6750\u5f85\u786e\u8ba4' : '\u672a\u914d\u7f6e\u89c4\u5219'
const mappingStatusColor = (status: string) => status === 'mapped' || status === 'unmapped_passthrough' ? 'green' : status === 'topic_pending' ? 'orange' : 'default'
const mappingModeLabel = (row: Row) => row.mapping_status === 'unmapped_passthrough' ? '\u539f\u7c7b\u76f4\u901a' : row.mapping_status === 'mapped' ? (row.group?.source_categories.length && row.group.source_categories.length > 1 ? '\u591a\u6765\u6e90\u5f52\u5e76' : '\u5355\u6765\u6e90\u6620\u5c04') : '\u2014'
export function OriginalCategoriesPage() {
  const [channel, setChannel] = useState<'male' | 'female'>('male')
  const [platform, setPlatform] = useState<string>()
  const [search, setSearch] = useState('')
  const [matchStatus, setMatchStatus] = useState<'all' | 'configured' | 'unmapped' | 'topic_pending'>('all')
  const [sortOrder, setSortOrder] = useState<'ascend' | 'descend'>('descend')
  const [page, setPage] = useState(1)
  const [detail, setDetail] = useState<Row>()
  const [targetId, setTargetId] = useState<string>()
  const [saving, setSaving] = useState(false)
  const queryClient = useQueryClient()
  const query = useQuery({
    queryKey: ['admin-original-categories-v17', channel], retry: false,
    queryFn: async ({ signal }) => {
      const [mappingResponse, categories, catalog] = await Promise.all([
        apiFetch<{ mapping: MappingData; mapping_version: string }>('/api/v1/admin/category-mapping', { signal }),
        apiFetch<Categories>(`/api/v1/writing/categories?channel=${channel}&include_unmapped=true`, { signal }),
        apiFetch<Catalog>('/api/v1/classification/catalog', { signal }),
      ])
      return { mapping: mappingResponse.mapping, version: mappingResponse.mapping_version, categories, catalog }
    },
  })
  const coverageStats = useQuery({
    queryKey: ['admin-original-category-coverage-v18', channel, platform, matchStatus],
    enabled: Boolean(query.data), retry: false,
    queryFn: ({ signal }) => {
      const params = new URLSearchParams({ channel })
      if (platform) params.set('platform', platform)
      if (matchStatus === 'unmapped' || matchStatus === 'topic_pending') params.set('mapping_status', matchStatus)
      return apiFetch<Coverage>(`/api/v1/admin/original-category-stats?${params}`, { signal })
    },
  })
  const statsByIdentity = useMemo(() => new Map((coverageStats.data?.categories ?? []).map(row => [JSON.stringify([row.genre ?? '', row.platform, row.original_category]), row.work_count])), [coverageStats.data])
  const rows: Row[] = useMemo(() => {
    const mapped = query.data?.mapping.channels[channel]?.groups.flatMap(group => group.source_categories.map(source => ({
      key: `${channel}:${source.platform}:${group.genre}:${source.original_category}`,
      channel, platform: source.platform, genre: group.genre, original_category: source.original_category,
      sample_size: statsByIdentity.get(JSON.stringify([group.genre, source.platform, source.original_category])) ?? 0,
      display_name: group.display_name, unified_subcategory_id: group.unified_subcategory_id,
      mapping_status: group.mapping_status, group,
    }))) ?? []
    const unmapped = (query.data?.categories.unmapped_source_categories ?? []).map(item => ({
      key: `${channel}:${item.platform}:${item.genre}:${item.original_category}`, channel,
      platform: item.platform, genre: item.genre, original_category: item.original_category,
      sample_size: statsByIdentity.get(JSON.stringify([item.genre, item.platform, item.original_category])) ?? 0,
      mapping_status: 'unmapped',
    } satisfies Row))
    return [...mapped, ...unmapped]
  }, [query.data, channel, statsByIdentity])
  const filtered = useMemo(() => rows.filter(row => (!platform || row.platform === platform)
    && (matchStatus === 'all' || (matchStatus === 'configured' ? row.mapping_status === 'mapped' || row.mapping_status === 'unmapped_passthrough' : row.mapping_status === matchStatus))
    && `${row.original_category} ${row.genre} ${row.display_name ?? ''} ${row.unified_subcategory_id ?? ''}`.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase())), [rows, platform, matchStatus, search])
  const filteredStats = useQuery({
    queryKey: ['admin-original-category-filtered-summary-v19', channel, filtered.map(row => row.key).join('|')],
    enabled: Boolean(query.data), retry: false,
    queryFn: ({ signal }) => {
      if (!filtered.length) return Promise.resolve({ category_count: 0, mapped_count: 0, passthrough_count: 0, unmapped_count: 0, topic_pending_count: 0, configured_rule_count: 0, configured_rules_with_current_samples: 0, configured_rules_without_current_samples: 0, observed_category_count: 0, unique_work_coverage: 0, mapped_unique_work_coverage: 0, categories: [] } satisfies Coverage)
      const params = new URLSearchParams({ channel })
      for (const row of filtered) params.append('identity', JSON.stringify([row.genre || '', row.platform, row.original_category]))
      return apiFetch<Coverage>(`/api/v1/admin/original-category-stats?${params}`, { signal })
    },
  })
  const groups = query.data?.mapping.channels[channel]?.groups ?? []
  const targetOptions = groups.filter(group => !detail || group.genre === detail.genre).map(group => ({ value: group.unified_subcategory_id, label: `${group.genre} / ${group.display_name}（${group.unified_subcategory_id}）` }))
  const submitMapping = () => {
    if (!query.data || !detail || !targetId) return
    const target = groups.find(group => group.unified_subcategory_id === targetId)
    if (!detail.genre || !target || target.channel !== channel || target.genre !== detail.genre) { message.error('目标细分类必须属于当前频道和一级题材。'); return }
    if (detail.group && detail.group.unified_subcategory_id !== targetId && detail.group.source_categories.length <= 1) { message.error('该细分类仅关联此来源，不能移走最后一个来源分类。'); return }
    Modal.confirm({ title: '确认修改原始分类映射？', okText: '确认保存', cancelText: '取消', content: <div>
      <p>平台：{platforms[detail.platform] ?? detail.platform} · {channelLabel(channel)}</p><p>原始分类：{detail.original_category}</p>
      <p>修改前：{detail.display_name ? `${detail.genre} / ${detail.display_name}（${detail.unified_subcategory_id}）` : '未匹配'}</p>
      <p>修改后：{target.genre} / {target.display_name}（{target.unified_subcategory_id}）</p>
      <Typography.Text type="secondary">平台身份和原始分类名称会保留，保存将执行版本校验、备份和原子替换。</Typography.Text>
    </div>, onOk: async () => {
      setSaving(true)
      try {
        const next = structuredClone(query.data.mapping)
        for (const group of next.channels[channel].groups) group.source_categories = group.source_categories.filter(source => !(source.platform === detail.platform && source.original_category === detail.original_category && group.genre === detail.genre))
        const destination = next.channels[channel].groups.find(group => group.unified_subcategory_id === targetId)
        if (!destination) throw new Error('目标细分类已不存在，请刷新后重试。')
        if (!destination.source_categories.some(source => source.platform === detail.platform && source.original_category === detail.original_category)) destination.source_categories.push({ platform: detail.platform, original_category: detail.original_category })
        next.mapping_version = `${query.data.version}-edit-${Date.now()}`
        await apiFetch('/api/v1/admin/category-mapping', { method: 'PUT', body: JSON.stringify({ expected_mapping_version: query.data.version, mapping: next }) })
        message.success('映射已保存。'); setDetail(undefined)
        await queryClient.invalidateQueries({ queryKey: ['admin-original-categories-v17'] })
        await queryClient.invalidateQueries({ queryKey: ['admin-category-mapping-v15'] })
      } catch (error) { message.error(error instanceof ApiError && error.status === 409 ? '映射版本已变化，修改未保存。请刷新后重试。' : error instanceof Error ? error.message : '保存失败。'); throw error }
      finally { setSaving(false) }
    } })
  }
  const columns: TableColumnsType<Row> = [
    { title: '平台', dataIndex: 'platform', width: 140, render: value => platforms[String(value)] ?? String(value) },
    { title: '频道', dataIndex: 'channel', width: 90, render: value => channelLabel(String(value)) },
    { title: '平台原始分类', dataIndex: 'original_category', width: 230 },
    { title: '当前命中作品数', dataIndex: 'sample_size', width: 135, align: 'right', sorter: (a, b) => a.sample_size - b.sample_size, sortOrder },
    { title: '\u89c4\u5219\u914d\u7f6e', dataIndex: 'mapping_status', width: 150, render: value => <Tag color={mappingStatusColor(String(value))}>{mappingStatusLabel(String(value))}</Tag> },
    { title: '\u6620\u5c04\u65b9\u5f0f', key: 'mapping_mode', width: 140, render: (_value, row) => mappingModeLabel(row) },
    { title: '\u7edf\u4e00\u9898\u6750', dataIndex: 'genre', width: 150, render: value => value || '\u9898\u6750\u5f85\u5224' },
    { title: '统一细分类', dataIndex: 'display_name', width: 170, render: value => value ?? <Typography.Text type="secondary">未匹配</Typography.Text> },
    { title: '\u64cd\u4f5c', key: 'action', fixed: 'right', width: 170, render: (_value, row) => <Space><Button type="link" onClick={() => setDetail(row)}>{'\u67e5\u770b\u8be6\u60c5'}</Button><Button type="link" onClick={() => { setDetail(row); setTargetId(row.unified_subcategory_id) }}>{row.mapping_status === 'mapped' ? '\u8c03\u6574\u6620\u5c04' : row.mapping_status === 'unmapped_passthrough' ? '\u67e5\u770b\u6620\u5c04\u65b9\u5f0f' : row.mapping_status === 'topic_pending' ? '\u7b49\u5f85\u9898\u6750\u5224\u5b9a' : '\u5efa\u7acb\u6620\u5c04'}</Button></Space> },
  ]
  const error = query.error instanceof ApiError && query.error.status === 503 && /未映射来源数据/.test(query.error.message)
    ? new Error('分类映射已读取，但只读作品分类来源数据暂不可用。请检查数据库连接后重试。') : query.error
  return <AdminPageShell title="平台原始分类" note="原始分类保留所属平台和频道身份；统一映射仅用于跨平台分析。" loading={query.isLoading} error={error} retry={() => void query.refetch()}>
    {query.data && <>
        <Alert type="info" showIcon message="同名原始分类按平台、频道和分类名称分别记录；没有明确对应关系的分类可以保持未匹配。作品覆盖数使用符合现有创作范围质量规则的唯一作品计算。" />
        {query.data.categories.source_data_status === 'unavailable' && <Alert type="warning" showIcon message="映射配置可用，但作品分类来源数据暂不可读取；映射定义仍可浏览。" description={query.data.categories.source_data_error ?? undefined} />}
        {(coverageStats.error || filteredStats.error) && <Alert type="warning" showIcon message="作品覆盖数量暂不可读取；分类名称和映射状态仍可浏览。" />}
      <Space wrap className="admin-filter-row">
        <Select value={channel} onChange={setChannel} options={[{ value: 'male', label: '男频' }, { value: 'female', label: '女频' }]} style={{ width: 120 }} />
        <Select allowClear placeholder="筛选平台" value={platform} onChange={value => { setPlatform(value); setPage(1) }} options={Object.entries(platforms).map(([value, label]) => ({ value, label }))} style={{ width: 190 }} />
        <Select value={matchStatus} onChange={value => { setMatchStatus(value); setPage(1) }} options={[{ value: 'all', label: '\u5168\u90e8\u72b6\u6001' }, { value: 'configured', label: '\u5df2\u914d\u7f6e\u6620\u5c04' }, { value: 'unmapped', label: '\u672a\u914d\u7f6e\u7ec6\u5206\u89c4\u5219' }, { value: 'topic_pending', label: '\u9898\u6750\u5f85\u786e\u8ba4' }]} style={{ width: 220 }} />
        <AdminSearch value={search} onSearch={value => { setSearch(value); setPage(1) }} placeholder={'\u641c\u7d22\u539f\u59cb\u5206\u7c7b\u3001\u9898\u6750\u6216 ID'} />
        <Button onClick={() => setSortOrder(order => order === 'descend' ? 'ascend' : 'descend')}>作品数：{sortOrder === 'descend' ? '从高到低' : '从低到高'}</Button>
        <Button onClick={() => void query.refetch()}>重新加载</Button><Tag color="blue">映射版本 {query.data.version}</Tag>
      </Space>
      <div className="admin-stat-grid category-stat-grid"><Card><Statistic title="\u5f53\u524d\u539f\u59cb\u5206\u7c7b\u8eab\u4efd" value={filteredStats.data?.category_count ?? '?'} /></Card><Card><Statistic title="\u5df2\u914d\u7f6e\u6620\u5c04\u8eab\u4efd" value={(filteredStats.data?.mapped_count ?? 0) + (filteredStats.data?.passthrough_count ?? 0)} /></Card><Card><Statistic title="\u5df2\u914d\u7f6e\u6620\u5c04\u547d\u4e2d\u7684\u72ec\u7acb\u4f5c\u54c1" value={filteredStats.data?.mapped_unique_work_coverage ?? '?'} /></Card><Card><Statistic title="\u5f85\u786e\u8ba4\u4f5c\u54c1\uff08\u5f53\u524d\u9891\u9053\uff09" value={query.data.catalog[channel]?.pending ?? '?'} /></Card><Card><Statistic title="\u672a\u914d\u7f6e\u7ec6\u5206\u89c4\u5219\u8eab\u4efd" value={filteredStats.data?.unmapped_count ?? '?'} /></Card><Card><Statistic title="\u9898\u6750\u5f85\u786e\u8ba4\u539f\u59cb\u5206\u7c7b\u8eab\u4efd" value={filteredStats.data?.topic_pending_count ?? '?'} /></Card></div>
      <Card className="admin-section-card"><Table rowKey="key" dataSource={filtered} pagination={{ current: page, onChange: setPage, pageSize: 20, showSizeChanger: true, pageSizeOptions: [20, 50, 100], showTotal: total => `共 ${total} 个原始分类` }} columns={columns} scroll={{ x: 1250 }} onChange={(_, __, sorter) => { if (!Array.isArray(sorter) && sorter.order) setSortOrder(sorter.order) }} onRow={record => ({ onClick: () => { setDetail(record); setTargetId(record.unified_subcategory_id) } })} /></Card>
      <Drawer title="平台原始分类详情" width={560} open={Boolean(detail)} onClose={() => setDetail(undefined)}>
        {detail ? <><Descriptions column={1} bordered items={[
          { key: 'platform', label: '平台', children: platforms[detail.platform] ?? detail.platform }, { key: 'channel', label: '频道', children: channelLabel(detail.channel) },
          { key: 'category', label: '平台原始分类', children: detail.original_category }, { key: 'works', label: '当前命中作品数', children: detail.sample_size },
          { key: 'status', label: '\u89c4\u5219\u662f\u5426\u914d\u7f6e', children: <Tag color={mappingStatusColor(detail.mapping_status)}>{mappingStatusLabel(detail.mapping_status)}</Tag> }, { key: 'mode', label: '\u6620\u5c04\u65b9\u5f0f', children: mappingModeLabel(detail) }, { key: 'genre', label: '\u7edf\u4e00\u9898\u6750', children: detail.genre || '\u9898\u6750\u5f85\u786e\u8ba4' },
          { key: 'subcategory', label: '统一细分类', children: detail.display_name ?? '未匹配' }, { key: 'version', label: '映射版本', children: query.data.version },
        ]} /><Alert style={{ marginTop: 16 }} type="info" message="作品仍保留原始平台分类；此映射只用于统一统计和创作方向选择。" />
          <Typography.Title level={5} style={{ marginTop: 20 }}>映射维护</Typography.Title>
          <Select showSearch optionFilterProp="label" allowClear placeholder="选择同频道和题材下的统一细分类" value={targetId} onChange={setTargetId} options={targetOptions} style={{ width: '100%' }} />
          <Button type="primary" style={{ marginTop: 12 }} loading={saving} disabled={!targetId} onClick={submitMapping}>确认映射变更</Button>
        </> : <Empty />}
      </Drawer>
    </>}
  </AdminPageShell>
}
