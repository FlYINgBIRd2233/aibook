import { useState } from 'react'
import { Alert, Button, Card, Descriptions, Drawer, Empty, Select, Space, Statistic, Table, Tag, Typography } from 'antd'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { apiFetch } from '../../../shared/api/client'
import { AdminPageShell } from '../components/AdminPageShell'
import { AdminSearch } from '../components/AdminSearch'
import type { AdminRow } from '../types/admin'

type TagItem = { name: string; work_count: number; appearance_count: number; coverage_rate: number; platforms: Array<{ platform: string; platform_name: string; work_count: number }> }
type TagResponse = { items?: TagItem[]; tag_count?: number; platform_tag_counts?: Record<string, number>; sample_count?: number; tagged_work_count?: number; tag_coverage_denominator?: number }
type WorkResponse = { items?: AdminRow[]; total?: number; page?: number; page_count?: number }
const platformLabels: Record<string, string> = { fanqie: '番茄小说', qidian: '起点中文网', qimao: '七猫小说', jjwxc: '晋江文学城' }
const channelOptions = [{ value: '\u7537\u9891', label: '男频' }, { value: '\u5973\u9891', label: '女频' }]

export function OriginalTagsPage() {
  const [platform, setPlatform] = useState<string>()
  const [channel, setChannel] = useState<string>()
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(1)
  const [workPage, setWorkPage] = useState(1)
  const [sort, setSort] = useState<'frequency' | 'name'>('frequency')
  const [selected, setSelected] = useState<TagItem | null>(null)
  const [detailPlatform, setDetailPlatform] = useState<string>()
  const [selectedWork, setSelectedWork] = useState<AdminRow | null>(null)
  const navigate = useNavigate()
  const pageSize = 20
  const query = useQuery({
    queryKey: ['admin-original-tags-v17c', platform, channel, search, page, pageSize, sort],
    queryFn: ({ signal }) => {
      const params = new URLSearchParams({ limit: String(pageSize), offset: String((page - 1) * pageSize) })
      if (platform) params.set('platform', platform)
      if (channel) params.set('gender', channel)
      if (search.trim()) params.set('q', search.trim())
      params.set('sort', sort)
      return apiFetch<TagResponse>(`/api/v1/analysis/tags?${params}`, { signal })
    }, retry: false,
  })
  const tags = query.data?.items ?? []
  const works = useQuery({
    queryKey: ['admin-tag-related-works-v17c', selected?.name, detailPlatform, channel, workPage],
    queryFn: ({ signal }) => {
      const params = new URLSearchParams({ tag: selected!.name, page: String(workPage), page_size: '20' })
      if (detailPlatform) params.set('platform', detailPlatform)
      if (channel) params.set('channel', channel === '\u7537\u9891' ? 'male' : 'female')
      return apiFetch<WorkResponse>(`/api/v1/classification/work-catalog?${params}`, { signal })
    }, enabled: Boolean(selected), retry: false,
  })
  const workDetail = useQuery({
    queryKey: ['admin-tag-work-detail-v17c', selectedWork?.work_pk],
    queryFn: ({ signal }) => apiFetch<AdminRow>(`/api/v1/classification/work-catalog/${selectedWork?.work_pk}`, { signal }),
    enabled: Boolean(selectedWork), retry: false,
  })
  const totalPlatformTagCount = Object.values(query.data?.platform_tag_counts ?? {}).reduce((sum, count) => sum + Number(count), 0)
  const stats = [
    { title: '原始标签总数', value: totalPlatformTagCount },
    { title: '涉及作品数量', value: query.data?.tagged_work_count ?? 0 },
    { title: '涉及平台数量', value: Object.keys(query.data?.platform_tag_counts ?? {}).length },
    ...Object.entries(query.data?.platform_tag_counts ?? {}).map(([code, count]) => ({ title: `${platformLabels[code] ?? code}标签数`, value: count })),
  ]

  return <AdminPageShell title="原始小标签" note="平台原始小标签是作品题材、设定和内容描述信息，是跨平台题材研究与创作素材推荐的重要原始数据；它不同于统一题材和标准内容特征。" loading={query.isLoading} error={query.error} retry={() => void query.refetch()}>
    {query.data && <>
      <Alert type="info" showIcon className="original-tag-intro" message="原始小标签保留平台采集值和平台身份，页面只读展示。标签名称相同也可能来自不同平台；打开标签可查看关联作品及来源平台。" style={{ marginBottom: 18 }} />
      <div className="admin-stat-grid" style={{ marginBottom: 20 }}>
        {stats.map(item => <Card key={item.title}><Statistic title={item.title} value={item.value} /></Card>)}
      </div>
      <Card className="admin-section-card" style={{ marginBottom: 16 }}>
        <Space wrap className="admin-filter-row">
          <Select allowClear placeholder="全部平台" value={platform} onChange={value => { setPlatform(value); setPage(1) }} options={Object.entries(platformLabels).map(([value, label]) => ({ value, label }))} style={{ width: 190 }} />
          <Select allowClear placeholder="全部频道" value={channel} onChange={value => { setChannel(value); setPage(1) }} options={channelOptions} style={{ width: 150 }} />
          <AdminSearch value={search} onSearch={value => { setSearch(value); setPage(1) }} placeholder="搜索标签名称" />
          <Select value={sort} onChange={setSort} options={[{ value: 'frequency', label: '按使用作品数排序' }, { value: 'name', label: '按标签名称排序' }]} style={{ width: 210 }} />
        </Space>
      </Card>
      <Card title={`标签列表 · ${query.data.tag_count ?? tags.length} 个匹配标签`}>
        <Table<TagItem> rowKey="name" loading={query.isFetching} dataSource={tags} pagination={{ current: page, pageSize, total: query.data.tag_count ?? tags.length, onChange: next => setPage(next), showTotal: total => `共 ${total} 个标签` }} scroll={{ x: 850 }} onRow={record => ({ onClick: () => { setSelected(record); setDetailPlatform(undefined); setWorkPage(1) }, style: { cursor: 'pointer' } })} columns={[
          { title: '原始标签', dataIndex: 'name', width: 220, render: (value: string) => <Button type="link" className="tag-work-title">{value}</Button> },
          { title: '所属平台', dataIndex: 'platforms', width: 280, render: (items: TagItem['platforms']) => <Space wrap>{items.map(item => <Tag key={item.platform}>{platformLabels[item.platform] ?? item.platform}</Tag>)}</Space> },
          { title: '使用作品数', dataIndex: 'work_count', width: 140, sorter: (a, b) => a.work_count - b.work_count, defaultSortOrder: 'descend' },
          { title: '覆盖率', dataIndex: 'coverage_rate', width: 120, render: value => `${value ?? 0}%` },
          { title: '操作', width: 100, render: () => <Typography.Text type="secondary">查看作品</Typography.Text> },
        ]} />
      </Card>
      <Drawer title={selected ? `标签详情 · ${selected.name}` : '标签详情'} width={700} open={Boolean(selected)} onClose={() => setSelected(null)}>
        {selected && <>
          <Descriptions bordered size="small" column={1} items={[
            { key: 'name', label: '标签名称', children: selected.name },
            { key: 'count', label: '关联作品数量', children: detailPlatform ? selected.platforms.find(item => item.platform === detailPlatform)?.work_count ?? 0 : selected.work_count },
            { key: 'sources', label: '来源平台', children: <Space wrap>{selected.platforms.map(item => <Tag key={item.platform}>{platformLabels[item.platform] ?? item.platform} · {item.work_count} 部</Tag>)}</Space> },
          ]} />
          <Space wrap style={{ width: '100%', margin: '18px 0' }}>
          <Select allowClear placeholder="全部来源平台" value={detailPlatform} onChange={value => { setDetailPlatform(value); setWorkPage(1) }} options={selected.platforms.map(item => ({ value: item.platform, label: platformLabels[item.platform] ?? item.platform }))} style={{ width: 210 }} />
            <Button onClick={() => navigate(`/admin/works?tag=${encodeURIComponent(selected.name)}${detailPlatform ? `&platform=${detailPlatform}` : ''}${channel ? `&channel=${channel === '\u7537\u9891' ? 'male' : 'female'}` : ''}`)}>在作品库中继续筛选</Button>
          </Space>
          <Typography.Title level={5}>关联作品</Typography.Title>
          {works.isError && <Alert type="error" message={works.error instanceof Error ? works.error.message : '关联作品加载失败'} />}
          {!works.isLoading && !works.isError && !(works.data?.items?.length) && <Empty description="当前筛选下没有关联作品" />}
          <Table<AdminRow> rowKey="work_pk" loading={works.isLoading} dataSource={works.data?.items ?? []} pagination={{ current: workPage, pageSize: 20, total: works.data?.total ?? 0, onChange: setWorkPage, showTotal: total => `共 ${total} 部作品` }} scroll={{ x: 650 }} columns={[
            { title: '作品名称', dataIndex: 'title', width: 190, render: (value: string, row) => <Button type="link" className="tag-work-title" onClick={() => setSelectedWork(row)}>{value || '未命名作品'}</Button> },
            { title: '作者', dataIndex: 'author', width: 120 }, { title: '平台原始分类', dataIndex: 'original_category', width: 140 },
            { title: '作品链接', dataIndex: 'work_url', width: 100, render: (value: string) => value ? <a href={value} target="_blank" rel="noreferrer">打开</a> : '—' },
          ]} />
        </>}
      </Drawer>
      <Drawer title={String(workDetail.data?.title ?? selectedWork?.title ?? '作品详情')} width={620} open={Boolean(selectedWork)} onClose={() => setSelectedWork(null)}>
        {workDetail.isLoading && <Typography.Text>正在加载作品详情…</Typography.Text>}
        {workDetail.isError && <Alert type="error" message={workDetail.error instanceof Error ? workDetail.error.message : '作品详情加载失败'} />}
        {workDetail.data && <Descriptions bordered column={1} size="small" items={[
          { key: 'title', label: '作品名称', children: String(workDetail.data.title ?? '—') },
          { key: 'author', label: '作者', children: String(workDetail.data.author ?? '—') },
          { key: 'platform', label: '平台', children: platformLabels[String(workDetail.data.platform)] ?? String(workDetail.data.platform ?? '—') },
          { key: 'category', label: '平台原始分类', children: String(workDetail.data.original_category ?? '—') },
          { key: 'url', label: '作品链接', children: workDetail.data.work_url ? <a href={String(workDetail.data.work_url)} target="_blank" rel="noreferrer">打开作品页</a> : '—' },
        ]} />}
      </Drawer>
    </>}
  </AdminPageShell>
}
