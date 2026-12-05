import { useMemo, useState } from 'react'
import { Alert, Button, Card, Checkbox, Col, Descriptions, Input, Row, Select, Space, Table, Tag, Typography, message } from 'antd'
import { useQuery } from '@tanstack/react-query'
import { apiFetch } from '../../../shared/api/client'
import { AdminPageShell } from '../components/AdminPageShell'

type ExportField = { id: string; label: string; group: string; source?: string; available?: boolean; unavailable_reason?: string }
type Options = { fields: ExportField[]; platforms: Array<{ platform: string; work_count: number }>; categories: Array<{ channel: string; category_l1: string; category_l2: string }>; serial_statuses: string[]; board_names: string[]; board_types: string[] }
type WorkOptions = { original_categories: Array<{ platform: string; channel: string; original_category: string; work_count: number }> }
type Filters = Record<string, string>
type Preview = { unique_work_count: number; row_count: number; granularity: string; fields: ExportField[]; sample_rows: Array<Record<string, unknown>>; rank_fields_selected: boolean }
const platformLabels: Record<string, string> = { fanqie: '番茄小说', qidian: '起点中文网', qimao: '七猫小说', jjwxc: '晋江文学城' }
const rankFields = new Set(['board_name', 'board_type', 'rank_category', 'rank_scope', 'rank_channel', 'platform_category', 'period_type', 'period_code', 'rank_position', 'captured_at'])
const femaleFields = new Set(['female_relation', 'female_genre', 'female_relation_type'])

export function ExportsPage() {
  const [filters, setFilters] = useState<Filters>({ channel: 'all' })
  const [fieldIds, setFieldIds] = useState<string[]>(['platform_work_id', 'title', 'author', 'platform', 'channel'])
  const [granularity, setGranularity] = useState<'work' | 'rank_detail'>('work')
  const [preview, setPreview] = useState<Preview | null>(null)
  const [busy, setBusy] = useState(false)
  const options = useQuery({ queryKey: ['admin-export-options-v17c'], queryFn: async ({ signal }) => {
    const [data, works] = await Promise.all([
      apiFetch<Options>('/api/v1/classification/export/options', { signal }),
      apiFetch<WorkOptions>('/api/v1/admin/works/options', { signal }),
    ])
    return { data, works }
  }, retry: false })
  const fields = options.data?.data.fields ?? []
  const grouped = useMemo(() => [...new Set(fields.map(field => field.group))], [fields])
  const filteredFields = fields.filter(field => field.available !== false
    && !(filters.channel === 'male' && femaleFields.has(field.id))
    && !(filters.channel === 'female' && field.id === 'male_genre'))
  const categoryRows = options.data?.data.categories ?? []
  const l1 = [...new Set(categoryRows.filter(row => filters.channel === 'all' || !filters.channel || row.channel === filters.channel).map(row => row.category_l1).filter(Boolean))]
  const l2 = [...new Set(categoryRows.filter(row => (filters.channel === 'all' || !filters.channel || row.channel === filters.channel) && (!filters.category_l1 || row.category_l1 === filters.category_l1)).map(row => row.category_l2).filter(Boolean))]
  const originalCategories = [...new Map((options.data?.works.original_categories ?? [])
    .filter(row => (!filters.platform || row.platform === filters.platform) && (filters.channel === 'all' || !filters.channel || row.channel === filters.channel))
    .map(row => [row.original_category, row])).values()]
  const changeFilter = (key: string, value?: string) => {
    setFilters(current => {
      const next = { ...current }
      if (!value || value === 'all') delete next[key]
      else next[key] = value
      if (key === 'category_l1') delete next.category_l2
      if (key === 'platform') delete next.original_category
      if (key === 'channel') { delete next.category_l1; delete next.category_l2; delete next.original_category }
      return next
    })
    setPreview(null)
  }
  const request = async (download: boolean) => {
    if (!fieldIds.length) { message.warning('请至少选择一个导出字段'); return }
    setBusy(true)
    try {
      const body = JSON.stringify({ filters, field_ids: fieldIds, granularity })
      if (!download) {
        const result = await apiFetch<Preview>('/api/v1/classification/export/preview', { method: 'POST', body, timeoutMs: 120000 })
        setPreview(result)
        return
      }
      const response = await fetch('/api/v1/classification/export/custom', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body })
      if (!response.ok) throw new Error(`HTTP ${response.status}: ${await response.text()}`)
      const blob = await response.blob()
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      const disposition = response.headers.get('Content-Disposition') ?? ''
      link.href = url
      link.download = disposition.match(/filename="?([^";]+)"?/i)?.[1] ?? 'novelscope_export.csv'
      link.click()
      URL.revokeObjectURL(url)
      message.success('CSV 已下载')
    } catch (error) { message.error(error instanceof Error ? error.message : '导出请求失败') }
    finally { setBusy(false) }
  }
  const channel = filters.channel ?? 'all'
  const clearFilters = () => { setFilters({ channel: 'all' }); setPreview(null) }

  return <AdminPageShell title="数据导出" note="组合筛选作品范围、选择真实可用字段，并由后端完成预览与 CSV 生成。" loading={options.isLoading} error={options.error} retry={() => void options.refetch()}>
    {options.data && <>
      <Card title="1. 选择导出范围" style={{ marginBottom: 18 }}>
        <div className="export-filter-grid">
          <label>平台<Select allowClear value={filters.platform} placeholder="全部平台" onChange={value => changeFilter('platform', value)} options={options.data.data.platforms.map(item => ({ value: item.platform, label: `${platformLabels[item.platform] ?? item.platform} · ${item.work_count}` }))} /></label>
          <label>频道<Select value={channel} onChange={value => changeFilter('channel', value)} options={[{ value: 'all', label: '全部频道' }, { value: 'male', label: '男频' }, { value: 'female', label: '女频' }, { value: 'unknown', label: '未知' }]} /></label>
          <label>统一一级题材<Select allowClear showSearch optionFilterProp="label" value={filters.category_l1} placeholder="全部题材" onChange={value => changeFilter('category_l1', value)} options={l1.map(value => ({ value, label: value }))} /></label>
          <label>统一细分类<Select allowClear showSearch optionFilterProp="label" value={filters.category_l2} placeholder="全部细分类" onChange={value => changeFilter('category_l2', value)} options={l2.map(value => ({ value, label: value }))} /></label>
          <label>平台原始分类<Select allowClear showSearch optionFilterProp="label" value={filters.original_category} placeholder="全部原始分类" onChange={value => changeFilter('original_category', value)} options={originalCategories.map(row => ({ value: row.original_category, label: `${row.original_category} · ${row.work_count}` }))} /></label>
          <label>原始小标签<Input allowClear value={filters.tag} placeholder="输入标签关键词" onChange={event => changeFilter('tag', event.target.value || undefined)} /></label>
          <label>连载状态<Select allowClear value={filters.serial_status} placeholder="全部状态" onChange={value => changeFilter('serial_status', value)} options={options.data.data.serial_statuses.map(value => ({ value, label: value }))} /></label>
          <label>榜单名称<Select allowClear showSearch optionFilterProp="label" value={filters.board_name} placeholder="全部榜单" onChange={value => changeFilter('board_name', value)} options={options.data.data.board_names.map(value => ({ value, label: value }))} /></label>
          <label>榜单类型<Select allowClear showSearch optionFilterProp="label" value={filters.board_type} placeholder="全部类型" onChange={value => changeFilter('board_type', value)} options={options.data.data.board_types.map(value => ({ value, label: value }))} /></label>
          <label>采集日期起始<Input type="date" value={filters.captured_from} onChange={event => changeFilter('captured_from', event.target.value || undefined)} /></label>
          <label>采集日期结束<Input type="date" value={filters.captured_to} onChange={event => changeFilter('captured_to', event.target.value || undefined)} /></label>
          <Space><Button onClick={clearFilters}>清空筛选</Button><Button onClick={() => void options.refetch()}>刷新筛选项</Button></Space>
        </div>
      </Card>
      <Card title="2. 选择导出字段" style={{ marginBottom: 18 }}>
        <Space wrap style={{ marginBottom: 12 }}><Button onClick={() => setFieldIds(filteredFields.map(field => field.id))}>全选可用字段</Button><Button onClick={() => setFieldIds([])}>清空字段</Button><Tag color="blue">已选 {fieldIds.length} 个字段</Tag></Space>
        <Row gutter={[14, 14]}>{grouped.map(group => <Col xs={24} xl={12} key={group}><Card className="export-field-group" size="small" title={group}>
          <Checkbox.Group value={fieldIds} onChange={values => setFieldIds(values as string[])} options={fields.filter(field => field.group === group).map(field => ({ value: field.id, label: <span title={field.source}>{field.label}{field.available === false && field.unavailable_reason ? `（${field.unavailable_reason}）` : ''}</span>, disabled: field.available === false || (channel === 'male' && femaleFields.has(field.id)) || (channel === 'female' && field.id === 'male_genre') }))} />
        </Card></Col>)}</Row>
      </Card>
      <Card title="3. 导出模式与预览" style={{ marginBottom: 18 }}>
        <Space wrap className="admin-filter-row">
          <label>导出模式<Select value={granularity} onChange={value => { setGranularity(value); setPreview(null) }} options={[{ value: 'work', label: '唯一作品（每本作品一行）' }, { value: 'rank_detail', label: '榜单明细（保留榜单记录）' }]} style={{ width: 300 }} /></label>
          <Button type="primary" disabled={!fieldIds.length || busy} loading={busy} onClick={() => void request(false)}>预览</Button>
          <Button danger disabled={!preview || busy} loading={busy} onClick={() => void request(true)}>下载 CSV</Button>
        </Space>
        {granularity === 'rank_detail' && !fieldIds.some(id => rankFields.has(id)) && <Alert style={{ marginTop: 14 }} type="warning" showIcon message="榜单明细模式至少需要选择一个榜单字段。" />}
      </Card>
      {preview && <Card title="预览结果"><Descriptions bordered size="small" column={{ xs: 1, md: 3 }} items={[
        { key: 'works', label: '符合条件的唯一作品', children: preview.unique_work_count },
        { key: 'rows', label: '导出行数', children: preview.row_count },
        { key: 'mode', label: '导出模式', children: preview.granularity === 'rank_detail' ? '榜单明细' : '唯一作品' },
      ]} />
        <Table style={{ marginTop: 16 }} rowKey={(_, index) => String(index)} dataSource={preview.sample_rows ?? []} pagination={false} scroll={{ x: 'max-content' }} columns={(preview.fields ?? []).map(field => ({ title: field.label, dataIndex: field.id, width: 180, render: (value: unknown) => typeof value === 'object' && value !== null ? JSON.stringify(value) : String(value ?? '—') }))} />
        <Typography.Text type="secondary">记录数量、预览数据及导出校验均来自后端。</Typography.Text>
      </Card>}
    </>}
  </AdminPageShell>
}
