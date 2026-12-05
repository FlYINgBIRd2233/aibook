import { Alert, Button, Card, Descriptions, Empty, Input, Modal, Select, Space, Statistic, Tag, Tree, Typography, message } from 'antd'
import type { DataNode } from 'antd/es/tree'
import { useMemo, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { apiFetch, ApiError } from '../../../shared/api/client'
import { AdminPageShell } from '../components/AdminPageShell'
import { AdminSearch } from '../components/AdminSearch'
import type { MappingData } from '../types/admin'

type CategoryResponse = {
  channel: string
  mapping_version: string
  genres: string[]
  items: Array<{ unified_subcategory_id: string; genre: string; display_name: string; mapping_status: string }>
  unmapped_source_categories: Array<{ genre: string | null; platform: string; original_category: string; sample_size: number; mapping_status: string; unmapped_reason?: string }>
  source_mapping_summary?: {
    configured_source_rule_count: number; configured_mapped_rule_count: number; configured_passthrough_rule_count: number
    observed_configured_category_count: number; observed_mapped_category_count: number
    observed_passthrough_category_count: number; observed_unconfigured_category_count: number
    topic_pending_category_count: number; configured_rules_without_current_sample_count: number
    unique_configured_work_count: number
  }
  source_data_status?: string
  source_data_error?: string | null
}
type CoverageResponse = { categories: Array<{ genre: string | null; platform: string; original_category: string; work_count: number; mapping_status: string }> }
type CatalogResponse = { male?: { pending?: number }; female?: { pending?: number } }

const platformNames: Record<string, string> = {
  fanqie: '\u756a\u8304\u5c0f\u8bf4', qidian: '\u8d77\u70b9\u4e2d\u6587\u7f51',
  qimao: '\u4e03\u732b\u5c0f\u8bf4', jjwxc: '\u664b\u6c5f\u6587\u5b66\u57ce',
}
const channelName = (channel: string) => channel === 'male' ? '\u7537\u9891' : channel === 'female' ? '\u5973\u9891' : '\u672a\u77e5'
const mappingModeKey = (group: MappingData['channels'][string]['groups'][number]) =>
  group.mapping_status === 'unmapped_passthrough' ? 'passthrough' : group.source_categories.length > 1 ? 'merge' : 'single'
const mappingModeName = (group: MappingData['channels'][string]['groups'][number]) =>
  mappingModeKey(group) === 'passthrough' ? '\u539f\u7c7b\u76f4\u901a' : mappingModeKey(group) === 'merge' ? '\u591a\u6765\u6e90\u5f52\u5e76' : '\u5355\u6765\u6e90\u6620\u5c04'

export function GenresPage() {
  const [channel, setChannel] = useState<'male' | 'female'>('male')
  const [search, setSearch] = useState('')
  const [mode, setMode] = useState<string>()
  const [selectedId, setSelectedId] = useState<string>()
  const [editing, setEditing] = useState(false)
  const [editedName, setEditedName] = useState('')
  const [saving, setSaving] = useState(false)
  const qc = useQueryClient()
  const query = useQuery({
    queryKey: ['admin-category-mapping-v15', channel],
    queryFn: async ({ signal }) => {
      const [m, c, coverage, catalog] = await Promise.all([
        apiFetch<{ mapping: MappingData; mapping_version: string }>('/api/v1/admin/category-mapping', { signal }),
        apiFetch<CategoryResponse>(`/api/v1/writing/categories?channel=${channel}&include_unmapped=true`, { signal }),
        apiFetch<CoverageResponse>(`/api/v1/admin/original-category-stats?channel=${channel}`, { signal }),
        apiFetch<CatalogResponse>('/api/v1/classification/catalog', { signal }),
      ])
      return { mapping: m.mapping, version: m.mapping_version, categories: c, coverage, catalog }
    }, retry: false,
  })
  const groups = query.data?.mapping.channels[channel]?.groups ?? []
  const filteredGroups = useMemo(() => groups.filter(g => {
    const q = search.trim().toLocaleLowerCase()
    return (!q || `${g.genre} ${g.display_name} ${g.unified_subcategory_id}`.toLocaleLowerCase().includes(q)) && (!mode || mappingModeKey(g) === mode)
  }), [groups, search, mode])
  const selected = groups.find(g => g.unified_subcategory_id === selectedId) ?? filteredGroups[0]
  const topGenres = new Set(groups.map(g => g.genre))
  const sourceSummary = query.data?.categories.source_mapping_summary
  const configuredSourceRuleCount = sourceSummary?.configured_source_rule_count ?? groups.reduce((n, g) => n + g.source_categories.length, 0)
  const currentHitWorkCount = (group: typeof groups[number]) => query.data?.coverage.categories
    .filter(row => row.genre === group.genre && group.source_categories.some(source => source.platform === row.platform && source.original_category === row.original_category))
    .reduce((total, row) => total + row.work_count, 0) ?? 0
  const treeData: DataNode[] = [...new Set(filteredGroups.map(g => g.genre))].sort().map(genre => ({
    key: `genre:${genre}`, title: <Typography.Text strong>{genre}</Typography.Text>, selectable: false,
    children: filteredGroups.filter(g => g.genre === genre).map(g => ({
      key: g.unified_subcategory_id,
      title: <div className="genre-tree-row"><span className="genre-tree-name">{g.display_name}</span><Tag color="green">{'\u5df2\u914d\u7f6e\u6620\u5c04'}</Tag><Typography.Text type="secondary">{mappingModeName(g)}</Typography.Text><Typography.Text type="secondary" className="genre-tree-id">{g.unified_subcategory_id}</Typography.Text></div>,
    })),
  }))
  const saveName = () => {
    if (!selected || !query.data || !editedName.trim()) return
    Modal.confirm({ title: '\u786e\u8ba4\u4fee\u6539\u7edf\u4e00\u7ec6\u5206\u7c7b\u540d\u79f0\uff1f', content: <div>{'\u539f\u540d\u79f0\uff1a'}<b>{selected.display_name}</b><br/>{'\u65b0\u540d\u79f0\uff1a'}<b>{editedName.trim()}</b><br/>{'\u552f\u4e00 ID \u5c06\u4fdd\u6301\u4e3a '}{selected.unified_subcategory_id}{'\u3002'}</div>, okText: '\u786e\u8ba4\u4fdd\u5b58', cancelText: '\u53d6\u6d88', onOk: async () => {
      setSaving(true)
      try {
        const next = structuredClone(query.data.mapping)
        const target = next.channels[channel].groups.find(g => g.unified_subcategory_id === selected.unified_subcategory_id)
        if (!target) throw new Error('\u6240\u9009\u7ec6\u5206\u7c7b\u5df2\u4e0d\u5b58\u5728\uff0c\u8bf7\u5237\u65b0\u540e\u91cd\u8bd5\u3002')
        target.display_name = editedName.trim()
        next.mapping_version = `${query.data.version}-edit-${Date.now()}`
        await apiFetch('/api/v1/admin/category-mapping', { method: 'PUT', body: JSON.stringify({ expected_mapping_version: query.data.version, mapping: next }) })
        message.success('\u7edf\u4e00\u7ec6\u5206\u7c7b\u540d\u79f0\u5df2\u4fdd\u5b58')
        setEditing(false)
        await qc.invalidateQueries({ queryKey: ['admin-category-mapping-v15'] })
      } catch (e) {
        message.error(e instanceof ApiError && e.status === 409 ? '\u914d\u7f6e\u7248\u672c\u5df2\u53d8\u5316\uff0c\u8bf7\u5237\u65b0\u540e\u91cd\u65b0\u786e\u8ba4\u3002' : e instanceof Error ? e.message : '\u4fdd\u5b58\u5931\u8d25')
        throw e
      } finally { setSaving(false) }
    } })
  }
  const pageError = query.error instanceof ApiError && query.error.status === 503 && /\u672a\u6620\u5c04\u6765\u6e90\u6570\u636e/.test(query.error.message)
    ? new Error('\u5206\u7c7b\u6620\u5c04\u5df2\u8bfb\u53d6\uff0c\u4f46\u53ea\u8bfb\u4f5c\u54c1\u5206\u7c7b\u6765\u6e90\u6570\u636e\u6682\u4e0d\u53ef\u7528\u3002\u8bf7\u68c0\u67e5\u6570\u636e\u5e93\u8fde\u63a5\u540e\u91cd\u8bd5\u3002') : query.error
  return <AdminPageShell title={'\u7edf\u4e00\u9898\u6750'} note={'NovelScope \u5c06\u4e0d\u540c\u5e73\u53f0\u7684\u539f\u59cb\u5206\u7c7b\u6620\u5c04\u5230\u5171\u540c\u5206\u6790\u53e3\u5f84\uff1b\u539f\u59cb\u5206\u7c7b\u4ecd\u4fdd\u7559\u5e73\u53f0\u8eab\u4efd\u3002'} loading={query.isLoading} error={pageError} retry={() => void query.refetch()}>
    {query.data && <>
      <Alert type="info" showIcon message={'\u7edf\u4e00\u9898\u6750\u7528\u4e8e\u8de8\u5e73\u53f0\u7edf\u8ba1\u548c\u521b\u4f5c\u9898\u6750\u9009\u62e9\u3002\u7537\u9891\u6309\u4e00\u7ea7\u9898\u6750\u4e0e\u7ec6\u5206\u7c7b\u7ec4\u7ec7\uff1b\u5973\u9891\u5c42\u7ea7\u7531\u6620\u5c04\u914d\u7f6e\u5b9a\u4e49\uff0c\u5173\u7cfb\u7c7b\u578b\u4e0d\u4f5c\u4e3a\u9898\u6750\u5c42\u7ea7\u3002'} style={{ marginBottom: 16 }} />
      {query.data.categories.source_data_status === 'unavailable' && <Alert type="warning" showIcon message={'\u6620\u5c04\u914d\u7f6e\u53ef\u7528\uff0c\u4f46\u4f5c\u54c1\u5206\u7c7b\u6765\u6e90\u6570\u636e\u5f53\u524d\u4e0d\u53ef\u8bfb\u53d6\uff1b\u5df2\u914d\u7f6e\u6620\u5c04\u4ecd\u53ef\u6d4f\u89c8\u3002'} description={query.data.categories.source_data_error ?? undefined} style={{ marginBottom: 16 }} />}
      <Space wrap className="admin-filter-row" style={{ marginBottom: 16 }}>
        <Select value={channel} onChange={v => { setChannel(v); setSelectedId(undefined) }} options={[{ value: 'male', label: '\u7537\u9891' }, { value: 'female', label: '\u5973\u9891' }]} style={{ width: 130 }} />
        <AdminSearch value={search} onSearch={setSearch} placeholder={'\u641c\u7d22\u4e00\u7ea7\u9898\u6750\u3001\u7ec6\u5206\u7c7b\u6216 ID'} />
        <Select allowClear placeholder={'\u6620\u5c04\u65b9\u5f0f'} value={mode} onChange={setMode} options={[{ value: 'merge', label: '\u591a\u6765\u6e90\u5f52\u5e76' }, { value: 'single', label: '\u5355\u6765\u6e90\u6620\u5c04' }, { value: 'passthrough', label: '\u539f\u7c7b\u76f4\u901a' }]} style={{ width: 180 }} />
        <Tag color="blue">{`\u7248\u672c ${query.data.version}`}</Tag>
        <Button onClick={() => void query.refetch()}>{'\u91cd\u65b0\u52a0\u8f7d'}</Button>
      </Space>
      <Alert type="info" showIcon style={{ marginBottom: 16 }} message={`\u89c4\u5219\u914d\u7f6e\u7248\u672c ${query.data.version}\uff1a\u5df2\u914d\u7f6e\u6765\u6e90\u89c4\u5219 ${configuredSourceRuleCount} \u6761\uff1b\u5f53\u524d\u547d\u4e2d ${sourceSummary?.observed_configured_category_count ?? '\u2014'} \u4e2a\u539f\u59cb\u5206\u7c7b\u8eab\u4efd\u3001${sourceSummary?.unique_configured_work_count ?? '\u2014'} \u90e8\u72ec\u7acb\u4f5c\u54c1\u3002\u53e6\u6709 ${sourceSummary?.configured_rules_without_current_sample_count ?? '\u2014'} \u6761\u89c4\u5219\u6682\u65e0\u5f53\u524d\u6837\u672c\uff0c${sourceSummary?.observed_unconfigured_category_count ?? '\u2014'} \u4e2a\u539f\u59cb\u5206\u7c7b\u5c1a\u672a\u914d\u89c4\u5219\uff1b\u9898\u6750\u5f85\u786e\u8ba4 ${sourceSummary?.topic_pending_category_count ?? '\u2014'} \u4e2a\u539f\u59cb\u5206\u7c7b\u8eab\u4efd\u3001${query.data.catalog[channel]?.pending ?? '\u2014'} \u90e8\u4f5c\u54c1\u3002`} />
      <div className="admin-stat-grid category-stat-grid">
        <Card><Statistic title={'\u4e00\u7ea7\u9898\u6750'} value={topGenres.size} /></Card>
        <Card><Statistic title={'\u7edf\u4e00\u7ec6\u5206\u7c7b'} value={groups.length} /></Card>
        <Card><Statistic title={'\u5df2\u914d\u7f6e\u6765\u6e90\u89c4\u5219\u6570'} value={configuredSourceRuleCount} /></Card>
        <Card><Statistic title={'\u5f53\u524d\u547d\u4e2d\u539f\u59cb\u5206\u7c7b\u8eab\u4efd'} value={sourceSummary?.observed_configured_category_count ?? '\u2014'} /></Card>
        <Card><Statistic title={'\u5f53\u524d\u547d\u4e2d\u72ec\u7acb\u4f5c\u54c1'} value={sourceSummary?.unique_configured_work_count ?? '\u2014'} /></Card>
        <Card><Statistic title={'\u5f85\u786e\u8ba4\u4f5c\u54c1'} value={query.data.catalog[channel]?.pending ?? '\u2014'} /></Card>
        <Card><Statistic title={'\u65e0\u7cbe\u786e\u7ec6\u5206\u89c4\u5219\u7684\u539f\u59cb\u5206\u7c7b\u6570'} value={sourceSummary?.observed_unconfigured_category_count ?? '\u2014'} /></Card>
        <Card><Statistic title={'\u9898\u6750\u5f85\u786e\u8ba4\u539f\u59cb\u5206\u7c7b\u8eab\u4efd'} value={sourceSummary?.topic_pending_category_count ?? '\u2014'} /></Card>
      </div>
      <div className="genre-detail-grid">
        <Card title={`${channelName(channel)}\u5206\u7c7b\u5c42\u7ea7`} extra={<Button size="small" onClick={() => setSelectedId(undefined)}>{'\u6e05\u9664\u9009\u62e9'}</Button>}>
          <Tree showLine defaultExpandAll treeData={treeData} selectedKeys={selected ? [selected.unified_subcategory_id] : []} onSelect={keys => setSelectedId(String(keys[0] ?? ''))} height={560} />
        </Card>
        <Card title={'\u7ec6\u5206\u7c7b\u8be6\u60c5'} extra={selected && <Button type="primary" onClick={() => { setEditedName(selected.display_name); setEditing(true) }}>{'\u4fee\u6539\u5c55\u793a\u540d\u79f0'}</Button>}>
          {selected ? <>
            <Descriptions column={1} bordered size="small">
              <Descriptions.Item label={'\u7edf\u4e00\u7ec6\u5206\u7c7b'}>{selected.display_name}</Descriptions.Item>
              <Descriptions.Item label="ID">{selected.unified_subcategory_id}</Descriptions.Item>
              <Descriptions.Item label={'\u9891\u9053'}>{channelName(selected.channel)}</Descriptions.Item>
              <Descriptions.Item label={'\u4e00\u7ea7\u9898\u6750'}>{selected.genre}</Descriptions.Item>
              <Descriptions.Item label={'\u89c4\u5219\u662f\u5426\u914d\u7f6e'}><Tag color="green">{'\u5df2\u914d\u7f6e\u6620\u5c04'}</Tag></Descriptions.Item>
              <Descriptions.Item label={'\u6620\u5c04\u65b9\u5f0f'}>{mappingModeName(selected)}（{selected.source_categories.length} {'\u4e2a\u6765\u6e90\u5206\u7c7b'}）</Descriptions.Item>
              <Descriptions.Item label={'\u5f53\u524d\u547d\u4e2d\u4f5c\u54c1\u6570'}>{currentHitWorkCount(selected)}</Descriptions.Item>
              <Descriptions.Item label={'\u4f5c\u54c1\u662f\u5426\u5f85\u786e\u8ba4'}>{query.data.catalog[channel]?.pending ?? '\u2014'} {'\u90e8\u5f53\u524d\u9891\u9053\u4f5c\u54c1\u5f85\u786e\u8ba4'}</Descriptions.Item>
              <Descriptions.Item label={'\u6620\u5c04\u89c4\u5219\u7248\u672c'}>{query.data.version}</Descriptions.Item>
            </Descriptions>
            <Typography.Title level={5} style={{ marginTop: 20 }}>{'\u5173\u8054\u7684\u5e73\u53f0\u539f\u59cb\u5206\u7c7b'}</Typography.Title>
            {selected.source_categories.length ? selected.source_categories.map((s, i) => <Tag key={`${s.platform}:${s.original_category}:${i}`} style={{ margin: '0 8px 8px 0' }}>{platformNames[s.platform] ?? s.platform}{' · '}{s.original_category}</Tag>) : <Empty description={'\u5f53\u524d\u6ca1\u6709\u5173\u8054\u6765\u6e90\u5206\u7c7b'} />}
          </> : <Empty description={'\u9009\u62e9\u5de6\u4fa7\u7ec6\u5206\u7c7b\u67e5\u770b\u8be6\u60c5'} />}
        </Card>
      </div>
      <Modal title={'\u4fee\u6539\u7edf\u4e00\u7ec6\u5206\u7c7b\u5c55\u793a\u540d\u79f0'} open={editing} confirmLoading={saving} onCancel={() => setEditing(false)} onOk={saveName} okText={'\u7ee7\u7eed'} cancelText={'\u53d6\u6d88'}>
        <Alert type="warning" showIcon message={'\u53ea\u4fee\u6539\u5c55\u793a\u540d\u79f0\uff0c\u4e0d\u4f1a\u6539\u53d8\u552f\u4e00 ID\u3001\u9891\u9053\u3001\u4e00\u7ea7\u9898\u6750\u6216\u4efb\u4f55\u5e73\u53f0\u539f\u59cb\u5206\u7c7b\u5173\u7cfb\u3002'} style={{ marginBottom: 12 }} />
        <Typography.Paragraph>{'\u539f\u503c\uff1a'}{selected?.display_name}</Typography.Paragraph>
        <Input aria-label={'\u65b0\u5c55\u793a\u540d\u79f0'} value={editedName} onChange={e => setEditedName(e.target.value)} maxLength={120} />
      </Modal>
    </>}
  </AdminPageShell>
}
