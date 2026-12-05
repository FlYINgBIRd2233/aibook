import { useMemo, useState } from 'react'
import { Alert, Button, Card, Checkbox, Collapse, Descriptions, Drawer, Input, Modal, Select, Space, Steps, Table, Tag, Typography, Upload, message } from 'antd'
import { InboxOutlined, ReloadOutlined } from '@ant-design/icons'
import type { UploadProps } from 'antd'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ApiError, apiFetch } from '../../../shared/api/client'
import { AdminPageShell } from '../components/AdminPageShell'
import type { AdminRow } from '../types/admin'

type PreviewRow = { sheet: string; source_row: number; raw: Record<string, unknown>; normalized: Record<string, unknown> }
type FieldMapping = { sheet: string; headers: string[]; mapping: Record<string, string>; unmapped_columns: string[] }
type PreviewResponse = {
  filename: string; platform: string; platform_name: string; platform_evidence: string; encoding: string; sha256: string
  row_count: number; new_work_count: number; existing_work_count: number; rank_record_count: number; duplicate_rank_key_count: number
  blocking_issue_count: number; blocking_record_count: number; warning_record_count: number; importable_record_count: number
  blocking_issues: string[]; warnings: string[]; warning_count: number; mappings: FieldMapping[]; preview: PreviewRow[]
  quality_check: Record<string, number>; metadata_suggestion: Record<string, unknown>; required_fields: string[]; optional_fields: string[]
  confirmation_token: string; rank_metadata_options?: Record<string, string[]>
  period_resolutions_by_platform?: Record<string, Record<string, { period_type?: string; period_code?: string; period_code_confirmed?: boolean }>>
}
type ImportResult = { batch_id: number; import_id?: number; file_name: string; platform: string; appearances: number; warning_count?: number; warnings?: string[]; duplicate_file?: boolean; message?: string }
type Problem = { key: string; kind: string; row: number | null; reason: string; raw?: Record<string, unknown> }

const platforms = [
  { value: 'fanqie', label: '番茄小说' }, { value: 'qidian', label: '起点中文网' },
  { value: 'qimao', label: '七猫小说' }, { value: 'jjwxc', label: '晋江文学城' },
]
const fieldNames: Record<string, string> = {
  work_id: '作品 ID', platform_work_id: '平台作品 ID', work_url: '作品链接', title: '作品名称', author: '作者', channel: '频道', work_gender: '作品性别', category: '平台原始分类',
  tags: '原始标签', description: '作品简介', word_count: '字数', rank: '榜单排名', board: '榜单名称', board_type: '榜单类型',
  serial_status: '连载状态', rank_channel: '榜单频道', rank_scope: '榜单范围', captured_at: '采集日期', captured_at_raw: '原始采集日期',
  rank_period: '榜单周期', source_work_id: '来源作品 ID',
  platform_code: '\u5e73\u53f0\u6807\u8bc6', non_v_avg_clicks: '\u975eV\u7ae0\u8282\u7ae0\u5747\u70b9\u51fb\u6570',
  total_recommend: '\u603b\u63a8\u8350', weekly_recommend: '\u5468\u63a8\u8350', monthly_tickets: '\u672c\u6708\u7968\u6570',
  monthly_ticket_rank: '\u6708\u7968\u6392\u540d', weekly_reward_people: '\u672c\u5468\u6253\u8d4f\u4eba\u6570',
  update_time: '\u66f4\u65b0\u65f6\u95f4', latest_chapter: '\u6700\u65b0\u7ae0\u8282', reading_count_raw: '\u5e73\u53f0\u539f\u59cb\u9605\u8bfb\u6307\u6807',
  popularity_total_raw: '\u7d2f\u8ba1\u4eba\u6c14\u503c', category1_name_raw: '\u4e00\u7ea7\u5206\u7c7b', category2_name_raw: '\u4e8c\u7ea7\u5206\u7c7b',
  review_count_total: '\u603b\u4e66\u8bc4\u6570', collection_count_current: '\u5f53\u524d\u88ab\u6536\u85cf\u6570',
  nutrition_count: '\u8425\u517b\u6db2\u6570', article_score: '\u6587\u7ae0\u79ef\u5206',
}
const valueNames: Record<string, Record<string, string>> = {
  rank_category: { new_book: '新书榜', non_new_book: '非新书榜' }, rank_scope: { total: '总榜', category: '分类榜' },
  channel: { male: '男频', female: '女频', all: '全频道', unknown: '未知' },
  category_mode: { single: '单分类', multiple: '多分类', not_applicable: '不适用' },
  period_type: { day: '日榜', week: '周榜', month: '月榜', season: '季度榜', year: '年榜', custom: '自定义周期' },
}
const batchFieldNames: Record<string, string> = {
  batch_id: '批次 ID', platform: '来源平台', file_name: '文件名', file_sha256: '文件 SHA-256',
  started_at: '开始时间', completed_at: '完成时间', captured_at: '榜单日期', success_count: '成功记录数',
  failed_count: '异常记录数', status: '批次状态', error_message: '错误信息', rank_metadata_json: '榜单元数据',
  import_id: '导入记录 ID', created_at: '创建时间', total_count: '总记录数', appearances: '榜单记录数',
}
const platformName = (value: string) => platforms.find(item => item.value === value)?.label ?? value
const translateValue = (field: string, value: unknown) => valueNames[field]?.[String(value)] ?? String(value ?? '—')
const readHeaders = (file: File) => new Promise<string[]>(resolve => {
  const reader = new FileReader()
  reader.onload = () => {
    const first = String(reader.result ?? '').replace(/^\uFEFF/, '').split(/\r?\n/, 1)[0] ?? ''
    resolve(first.split(',').map(value => value.trim().replace(/^"|"$/g, '')))
  }
  reader.onerror = () => resolve([])
  reader.readAsText(file.slice(0, 128 * 1024))
})
function problemsFrom(response: PreviewResponse): Problem[] {
  const problems: Problem[] = []
  for (const mapping of response.mappings ?? []) for (const field of mapping.unmapped_columns ?? []) {
    problems.push({ key: `unmapped-${mapping.sheet}-${field}`, kind: '未识别字段', row: null, reason: `${mapping.sheet}：字段“${field}”没有对应的导入字段；如属非必要信息，可继续并保留在原始文件中。`, raw: { field } })
  }
  const add = (text: string, kind: string, index: number) => {
    const rowMatch = text.match(/(?:row|第)\s*(\d+)/i)
    const row = rowMatch ? Number(rowMatch[1]) : null
    const previewRow = row === null ? undefined : response.preview.find(item => item.source_row === row)
    problems.push({ key: `${kind}-${index}-${text}`, kind, row, reason: text, raw: previewRow?.raw })
  }
  ;(response.blocking_issues ?? []).forEach((text, index) => add(text, '阻断错误', index))
  ;(response.warnings ?? []).forEach((text, index) => add(text, /duplicate|重复/i.test(text) ? '重复记录' : /invalid|format|异常|格式/i.test(text) ? '格式错误' : '普通警告', index))
  return problems
}

export function ImportsPage() {
  const [file, setFile] = useState<File | null>(null)
  const [headers, setHeaders] = useState<string[]>([])
  const [platform, setPlatform] = useState<string>()
  const [preview, setPreview] = useState<PreviewResponse | null>(null)
  const [result, setResult] = useState<ImportResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [successOpen, setSuccessOpen] = useState(false)
  const [step, setStep] = useState(0)
  const [issueFilter, setIssueFilter] = useState<string>()
  const [errorsOnly, setErrorsOnly] = useState(false)
  const [rankMetadata, setRankMetadata] = useState<Record<string, unknown>>({})
  const [selectedBatchId, setSelectedBatchId] = useState<number>()
  const queryClient = useQueryClient()

  const history = useQuery({ queryKey: ['admin-import-batches-v15'], queryFn: ({ signal }) => apiFetch<{ items?: AdminRow[] }>('/api/v1/classification/batches', { signal }), retry: false })
  const batch = useQuery({ queryKey: ['admin-import-detail-v15', selectedBatchId], queryFn: ({ signal }) => apiFetch<AdminRow>(`/api/v1/classification/batches/${selectedBatchId}`, { signal }), enabled: Boolean(selectedBatchId), retry: false })
  const resultBatch = useQuery({ queryKey: ['admin-import-result-detail-v15', result?.batch_id], queryFn: ({ signal }) => apiFetch<AdminRow>(`/api/v1/classification/batches/${result?.batch_id}`, { signal }), enabled: Boolean(result), retry: false })
  const issues = useMemo(() => preview ? problemsFrom(preview) : [], [preview])
  const filteredIssues = issues.filter(item => (!issueFilter || item.kind === issueFilter) && (!errorsOnly || ['阻断错误', '格式错误'].includes(item.kind)))
  const recognizedCount = preview?.mappings.reduce((count, sheet) => count + Object.keys(sheet.mapping).length, 0) ?? 0
  const unmappedCount = preview?.mappings.reduce((count, sheet) => count + sheet.unmapped_columns.length, 0) ?? 0
  const missingRequired = (preview?.required_fields ?? []).filter(field => !preview?.mappings.some(sheet => field in sheet.mapping) && !(field === 'platform_work_id' && preview?.mappings.some(sheet => 'work_id' in sheet.mapping)))

  const uploadProps: UploadProps = {
    accept: '.csv,.xlsx,.xlsm,.xls,text/csv', multiple: false, showUploadList: false, disabled: busy,
    beforeUpload: async candidate => {
      const extension = candidate.name.toLowerCase().match(/\.[^.]+$/)?.[0]
      if (!extension || !['.csv', '.xlsx', '.xlsm', '.xls'].includes(extension)) {
        message.error('文件格式不受支持，请选择 CSV、XLSX、XLSM 或 XLS 文件。'); return Upload.LIST_IGNORE
      }
      setFile(candidate); setHeaders(extension === '.csv' ? await readHeaders(candidate) : []); setPreview(null); setResult(null); setStep(0)
      return false
    },
  }
  const reset = () => { setFile(null); setHeaders([]); setPlatform(undefined); setPreview(null); setResult(null); setRankMetadata({}); setStep(0); setIssueFilter(undefined); setErrorsOnly(false); setSuccessOpen(false) }
  const previewFile = async () => {
    if (!file) return
    setBusy(true); setResult(null)
    try {
      const form = new FormData(); form.append('file', file); if (platform) form.append('platform', platform)
      const data = await apiFetch<PreviewResponse>('/api/v1/classification/preview', { method: 'POST', body: form, timeoutMs: 120000 })
      setPreview(data)
      const suggestedCategory = String(data.metadata_suggestion.rank_category ?? '')
      const periodSuggestion = data.period_resolutions_by_platform?.[data.platform]?.[suggestedCategory]
      setRankMetadata({ ...data.metadata_suggestion, platform: data.platform,
        period_type: data.metadata_suggestion.period_type ?? periodSuggestion?.period_type ?? '',
        period_code: data.metadata_suggestion.period_code ?? periodSuggestion?.period_code ?? '',
        period_code_confirmed: data.metadata_suggestion.period_code_confirmed ?? periodSuggestion?.period_code_confirmed ?? false,
      }); setPlatform(data.platform); setStep(1)
      message.success(`解析完成：${data.row_count} 条记录，编码为 ${data.encoding}。`)
    } catch (error) { setPreview(null); setStep(0); message.error(error instanceof ApiError ? error.message : '预览解析失败，请检查文件和平台。') }
    finally { setBusy(false) }
  }
  const confirmImport = () => Modal.confirm({
    title: '\u786e\u8ba4\u5bfc\u5165\u6570\u636e\uff1f', content: `\u7cfb\u7edf\u5c06\u901a\u8fc7\u540e\u7aef\u4e8b\u52a1\u5bfc\u5165 ${preview?.importable_record_count ?? 0} \u6761\u6709\u6548\u8bb0\u5f55\u3002`,
    okText: '\u786e\u8ba4\u5bfc\u5165', cancelText: '\u8fd4\u56de\u68c0\u67e5', okButtonProps: { danger: true }, onOk: async () => {
      if (!file || !preview || busy) return
      setBusy(true)
      try {
        const form = new FormData(); form.append('file', file); form.append('platform', preview.platform)
        form.append('preview_token', preview.confirmation_token)
        form.append('rank_metadata_json', JSON.stringify({ ...rankMetadata, platform: preview.platform }))
        const imported = await apiFetch<ImportResult>('/api/v1/classification/confirm', { method: 'POST', body: form, timeoutMs: 120000 })
        if (imported.duplicate_file) {
          message.warning(imported.message ?? '\u540e\u7aef\u5df2\u963b\u6b62\u91cd\u590d\u6587\u4ef6\uff0c\u6ca1\u6709\u6267\u884c\u5bfc\u5165\u3002')
          return
        }
        const batch = await apiFetch<AdminRow>(`/api/v1/classification/batches/${imported.batch_id}`)
        if (batch.status !== 'succeeded') {
          message.error(`\u6279\u6b21\u72b6\u6001\u4e3a ${String(batch.status ?? '\u672a\u77e5')}\uff0c\u540e\u7aef\u672a\u786e\u8ba4\u5bfc\u5165\u6210\u529f\u3002`)
          await queryClient.invalidateQueries({ queryKey: ['admin-import-batches-v15'] })
          return
        }
        setResult(imported); setStep(2); setSuccessOpen(true)
        await queryClient.invalidateQueries({ queryKey: ['admin-import-batches-v15'] })
        await queryClient.refetchQueries({ queryKey: ['admin-import-batches-v15'] })
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) { setPreview(null); setStep(0); message.error('\u9884\u89c8\u4ee4\u724c\u5df2\u8fc7\u671f\u6216\u6587\u4ef6\u5185\u5bb9\u53d1\u751f\u53d8\u5316\uff0c\u8bf7\u91cd\u65b0\u89e3\u6790\u540e\u518d\u786e\u8ba4\u3002') }
        else message.error(error instanceof ApiError ? error.message : '\u5bfc\u5165\u5931\u8d25\uff0c\u8bf7\u68c0\u67e5\u540e\u91cd\u8bd5\u3002')
      } finally { setBusy(false) }
    },
  })

  return <AdminPageShell title="数据导入" note="上传后由系统自动识别平台与字段；预览确认前不会写入作品数据库。" loading={false}>
    <Steps current={step} style={{ marginBottom: 24 }} items={[{ title: '选择文件' }, { title: '数据预览与确认' }, { title: '导入结果' }]} />
    <Card title="1. 选择数据文件" style={{ background: '#f8f6ff', marginBottom: 20 }}>
      <Upload.Dragger {...uploadProps}><p><InboxOutlined style={{ fontSize: 32 }} /></p><p className="ant-upload-text">点击选择文件，或将平台导出文件拖到此处</p><p className="ant-upload-hint">支持 CSV、XLSX、XLSM、XLS；平台列名由现有导入器自动识别。</p></Upload.Dragger>
      <Typography.Text type="secondary">支持番茄小说、起点中文网、七猫小说和晋江文学城。上传和预览阶段不会修改数据库。</Typography.Text>
      {file && <Descriptions style={{ marginTop: 16 }} bordered size="small" column={{ xs: 1, md: 3 }} items={[
        { key: 'name', label: '文件名', children: file.name }, { key: 'size', label: '文件大小', children: `${(file.size / 1024).toFixed(1)} KB` },
        { key: 'encoding', label: '文件编码', children: preview?.encoding ?? '预览时由后端识别' }, { key: 'headers', label: '识别字段数', children: preview ? recognizedCount + unmappedCount : headers.length || '解析时识别' },
        { key: 'platform', label: '来源平台', children: preview ? platformName(preview.platform) : platform ? platformName(platform) : '预览时自动识别' },
      ]} />}
      <Space wrap style={{ marginTop: 16 }}><Select allowClear placeholder="平台无法识别时请选择" value={platform} onChange={setPlatform} options={platforms} style={{ width: 260 }} /><Button type="primary" disabled={!file || busy} loading={busy} onClick={() => void previewFile()}>上传并解析</Button><Button disabled={!file || busy} onClick={reset}>清空</Button></Space>
    </Card>

    {preview && <>
      <Card title="2. 字段自动识别" style={{ background: '#f2f8ff', marginBottom: 20 }}>
        <Typography.Paragraph>识别平台：<b>{platformName(preview.platform)}</b> · {preview.platform_evidence || '由平台字段规则识别'}。已匹配 {recognizedCount} 个标准字段，未识别 {unmappedCount} 个原始字段。</Typography.Paragraph>
        <Table size="small" pagination={false} rowKey={row => `${row.sheet}:${row.source}`} dataSource={preview.mappings.flatMap(sheet => [
          ...Object.entries(sheet.mapping).map(([standard, source]) => ({ sheet: sheet.sheet, source, standard })),
          ...sheet.unmapped_columns.map(source => ({ sheet: sheet.sheet, source, standard: '' })),
        ])} columns={[
          { title: '工作表', dataIndex: 'sheet', width: 140 }, { title: '文件原始字段', dataIndex: 'source' },
          { title: '系统识别字段', dataIndex: 'standard', render: (value: string) => value ? fieldNames[value] ?? value : <Tag color="orange">未识别</Tag> },
          { title: '识别状态', dataIndex: 'standard', render: (value: string) => value ? <Tag color="green">自动匹配</Tag> : <Tag color="orange">跳过此可选字段</Tag> },
        ]} />
        <Alert style={{ marginTop: 12 }} type={missingRequired.length ? 'error' : unmappedCount ? 'warning' : 'success'} showIcon message={missingRequired.length
          ? `缺少必需字段：${missingRequired.map(field => fieldNames[field] ?? field).join('、')}。请检查文件或选择正确平台，当前不能确认导入。`
          : unmappedCount ? `有 ${unmappedCount} 个字段无法自动识别；这些字段不会被导入，原始数据仍保留在所选文件中。`
            : `必需字段已匹配：${(preview.required_fields ?? []).map(field => fieldNames[field] ?? field).join('、') || '以后端校验为准'}。`} />
      </Card>
      <Card title="3. 数据预览与校验" style={{ background: '#f4fbf6', marginBottom: 20 }}>
        <Descriptions bordered size="small" column={{ xs: 1, md: 4 }} items={[
          { key: 'rows', label: '文件记录数', children: preview.row_count }, { key: 'valid', label: '可导入记录', children: preview.importable_record_count },
          { key: 'new', label: '新增作品', children: preview.new_work_count }, { key: 'existing', label: '已存在作品', children: preview.existing_work_count },
          { key: 'ranks', label: '榜单记录', children: preview.rank_record_count }, { key: 'duplicates', label: '重复榜单记录', children: preview.duplicate_rank_key_count },
          { key: 'blocked', label: '阻断记录', children: preview.blocking_record_count }, { key: 'warnings', label: '警告数量', children: preview.warning_count },
        ]} />
        <Table style={{ marginTop: 16 }} rowKey={row => `${row.sheet}-${row.source_row}`} scroll={{ x: 1300 }} dataSource={preview.preview ?? []} pagination={{ pageSize: 10, showTotal: total => `接口返回 ${total} 条预览记录` }} columns={[
          { title: '文件行号', dataIndex: 'source_row' }, { title: '作品名称', render: (_: unknown, row: PreviewRow) => String(row.normalized.title ?? '—') },
          { title: '作者', render: (_: unknown, row: PreviewRow) => String(row.normalized.author ?? '—') }, { title: '平台', render: () => platformName(preview.platform) },
          { title: '作品 ID', render: (_: unknown, row: PreviewRow) => String(row.normalized.work_id ?? '—') }, { title: '频道', render: (_: unknown, row: PreviewRow) => String(row.normalized.channel ?? row.normalized.work_gender ?? '—') },
          { title: '平台原始分类', render: (_: unknown, row: PreviewRow) => String(row.normalized.category ?? '—') }, { title: '榜单排名', render: (_: unknown, row: PreviewRow) => String(row.normalized.rank ?? '—') },
          { title: '榜单日期', render: (_: unknown, row: PreviewRow) => String(row.normalized.captured_at ?? row.normalized.board_period ?? '—') },
          { title: '校验状态', render: (_: unknown, row: PreviewRow) => issues.some(issue => issue.row === row.source_row && issue.kind === '阻断错误') ? <Tag color="red">阻断导入</Tag> : <Tag color="green">待确认</Tag> },
        ]} />
        <Typography.Text type="secondary">预览行数上限及校验结果均来自后端接口。</Typography.Text>
      </Card>
      <Card title="4. 错误、警告、重复与未识别字段" style={{ background: '#fff9f0', marginBottom: 20 }}>
        <Space wrap style={{ marginBottom: 12 }}><Select allowClear placeholder="全部问题类型" value={issueFilter} onChange={setIssueFilter} options={['阻断错误', '普通警告', '重复记录', '未识别字段', '格式错误'].map(value => ({ value, label: value }))} style={{ width: 220 }} /><Button type={errorsOnly ? 'primary' : 'default'} onClick={() => setErrorsOnly(value => !value)}>{errorsOnly ? '显示全部问题' : '只看错误'}</Button><Tag color="red">阻断 {preview.blocking_issue_count}</Tag><Tag color="blue">警告 {preview.warning_count}</Tag><Tag color="orange">重复 {preview.duplicate_rank_key_count}</Tag></Space>
        {preview.blocking_issue_count > 0 && <Alert type="error" showIcon message="存在阻断问题，不能导入。请修正源文件后重新预览。" description={(preview.blocking_issues ?? []).slice(0, 20).join('；')} />}
        <Table style={{ marginTop: 12 }} rowKey="key" scroll={{ x: 1000 }} dataSource={filteredIssues} pagination={{ pageSize: 10 }} columns={[
          { title: '问题类型', dataIndex: 'kind', width: 150 }, { title: 'CSV 行号', dataIndex: 'row', width: 100, render: (value: number | null) => value ?? '接口未提供' },
          { title: '原因', dataIndex: 'reason', width: 420 }, { title: '原始字段值', dataIndex: 'raw', render: (value?: Record<string, unknown>) => value ? <pre style={{ whiteSpace: 'pre-wrap' }}>{JSON.stringify(value)}</pre> : '接口未提供结构化问题明细' },
        ]} />
        <Typography.Text type="secondary">后端目前以问题消息提供错误详情；只有消息包含行号且该行位于预览结果时才会显示原始值。</Typography.Text>
      </Card>
      <Card title="5. 确认导入" style={{ marginBottom: 20 }}>
        <Typography.Paragraph>确认榜单元数据建议。用户确认后，后端将校验原文件哈希和一次性令牌，并通过事务提交。</Typography.Paragraph>
        <Space direction="vertical" style={{ width: '100%' }} size="middle">
          <label>榜单名称 <Input style={{ width: 300 }} value={String(rankMetadata.rank_name ?? '')} onChange={event => setRankMetadata(current => ({ ...current, rank_name: event.target.value }))} placeholder="填写榜单名称" /></label>
          <Space wrap>
            {(['rank_category', 'rank_scope', 'channel', 'category_mode', 'period_type'] as const).map(field => {
              const fallback: Record<string, string[]> = { category_mode: ['single', 'multiple', 'not_applicable'], period_type: ['日榜', '周榜', '月榜', '累计榜', '平台自定义', '不适用'] }
              const options = preview.rank_metadata_options?.[field] ?? fallback[field] ?? []
              return <label key={field}>{({ rank_category: '榜单类型', rank_scope: '榜单范围', channel: '频道', category_mode: '分类方式', period_type: '榜单周期' })[field]} <Select style={{ width: 170 }} value={String(rankMetadata[field] ?? '') || undefined} options={options.map(value => ({ value, label: translateValue(field, value) }))} onChange={value => setRankMetadata(current => ({ ...current, [field]: value }))} /></label>
            })}
            {rankMetadata.category_mode !== 'multiple' && <label>平台分类 <Input style={{ width: 220 }} value={String(rankMetadata.platform_category ?? '')} onChange={event => setRankMetadata(current => ({ ...current, platform_category: event.target.value }))} /></label>}
            <label>周期编号 <Input style={{ width: 200 }} value={String(rankMetadata.period_code ?? '')} onChange={event => setRankMetadata(current => ({ ...current, period_code: event.target.value, period_code_confirmed: false }))} placeholder="如 2026-11-16" /></label>
          </Space>
          <Checkbox checked={Boolean(rankMetadata.period_code_confirmed)} onChange={event => setRankMetadata(current => ({ ...current, period_code_confirmed: event.target.checked }))}>我已核对榜单周期编号</Checkbox>
          {Array.isArray(rankMetadata.conflicts) && rankMetadata.conflicts.length > 0 && <Alert type="warning" showIcon message="后端发现元数据冲突，请核对选中值。" description={JSON.stringify(rankMetadata.conflicts)} />}
        </Space>
        <Alert style={{ marginTop: 16 }} type="warning" showIcon message="确认操作会将所选文件、平台、预览令牌和元数据建议一并提交。" description="正式数据库只会在点击确认后由后端导入事务写入。" />
        <Button style={{ marginTop: 16 }} type="primary" danger disabled={busy || preview.blocking_issue_count > 0 || missingRequired.length > 0 || !preview.confirmation_token || !rankMetadata.rank_name || !rankMetadata.rank_category || !rankMetadata.rank_scope || !rankMetadata.channel || !rankMetadata.period_type || !rankMetadata.period_code || !rankMetadata.period_code_confirmed} loading={busy} onClick={confirmImport}>确认导入（{preview.importable_record_count} 条）</Button>
      </Card>
    </>}

    {result && <Card title="6. 导入结果" style={{ background: '#f2fbf4', marginBottom: 20 }}>
      <Alert type={result.duplicate_file ? 'warning' : 'success'} showIcon message={result.duplicate_file ? '已阻止重复文件导入' : '导入完成'} description={result.message} />
      <Descriptions style={{ marginTop: 16 }} bordered column={{ xs: 1, md: 3 }} items={[
        { key: 'batch', label: '批次 ID', children: result.batch_id }, { key: 'platform', label: '来源平台', children: platformName(result.platform) },
        { key: 'ranks', label: '榜单记录', children: result.appearances }, { key: 'warnings', label: '警告数量', children: result.warning_count ?? 0 },
        { key: 'file', label: '文件名', children: result.file_name }, { key: 'time', label: '完成时间', children: String(resultBatch.data?.completed_at ?? (resultBatch.isLoading ? '读取中…' : '请查看批次历史')) },
        { key: 'new', label: '新增作品（预览）', children: preview?.new_work_count ?? '—' }, { key: 'existing', label: '已有作品（预览）', children: preview?.existing_work_count ?? '—' },
      ]} />
      {result.warnings?.length ? <Collapse style={{ marginTop: 12 }} items={[{ key: 'warnings', label: '导入警告详情', children: <pre>{result.warnings.join('\n')}</pre> }]} /> : null}
      <Space style={{ marginTop: 16 }}><Button icon={<ReloadOutlined />} onClick={reset}>导入另一份文件</Button><Button onClick={() => window.location.assign('/admin/works')}>查看作品库</Button><Button onClick={() => void history.refetch()}>刷新批次历史</Button></Space>
    </Card>}

    <Modal open={successOpen} title={'\u5bfc\u5165\u6210\u529f\uff01'} okText={'\u786e\u5b9a'} cancelButtonProps={{ style: { display: 'none' } }} onOk={() => { setSuccessOpen(false); reset(); window.scrollTo({ top: 0, behavior: 'smooth' }) }} onCancel={() => setSuccessOpen(false)}>
      <Typography.Paragraph>{'\u6587\u4ef6\u300c'}{result?.file_name ?? file?.name ?? ''}{'\u300d\u5df2\u6210\u529f\u5bfc\u5165\u3002'}</Typography.Paragraph>
      <Descriptions bordered size="small" column={1} items={[
        { key: 'batch', label: '\u5bfc\u5165\u6279\u6b21 ID', children: result?.batch_id ?? '\u2014' },
        { key: 'records', label: '\u540e\u7aef\u6210\u529f\u8bb0\u5f55\u6570', children: String(resultBatch.data?.success_count ?? '\u2014') },
        { key: 'appearances', label: '\u699c\u5355\u8bb0\u5f55\u6570', children: result?.appearances ?? '\u2014' },
      ]} />
    </Modal>

    <Card title="7. 导入批次历史" extra={<Button onClick={() => void history.refetch()}>刷新</Button>}>
      {history.isError && <Alert type="error" message="无法读取导入历史" description={history.error instanceof Error ? history.error.message : '请求失败'} />}
      <Table rowKey={row => String(row.batch_id ?? row.import_id ?? row.id)} loading={history.isLoading} dataSource={history.data?.items ?? []} scroll={{ x: 1100 }} pagination={{ pageSize: 15, showTotal: total => `共 ${total} 个批次` }} columns={[
        { title: '批次 ID', dataIndex: 'batch_id' }, { title: '文件名', dataIndex: 'file_name' }, { title: '来源平台', dataIndex: 'platform', render: (value: string) => platformName(value) },
        { title: '导入时间', dataIndex: 'completed_at' }, { title: '成功记录', dataIndex: 'success_count' },
        { title: '异常记录', dataIndex: 'failed_count', render: (value: unknown) => value ?? 0 }, { title: '批次状态', dataIndex: 'status', render: (value: string) => <Tag color={value === 'completed' ? 'green' : value === 'failed' ? 'red' : 'default'}>{({ completed: '已完成', failed: '失败', processing: '处理中' } as Record<string, string>)[value] ?? value ?? '—'}</Tag> },
        { title: '操作', render: (_: unknown, row: AdminRow) => <Button size="small" onClick={() => { const id = Number(row.batch_id ?? row.id); if (id) setSelectedBatchId(id) }}>查看详情</Button> },
      ]} />
    </Card>
    <Drawer title={selectedBatchId ? `导入批次 ${selectedBatchId}` : '导入批次'} open={Boolean(selectedBatchId)} onClose={() => setSelectedBatchId(undefined)} width={720}>
      {batch.isLoading && <Typography.Text>正在读取批次详情…</Typography.Text>}
      {batch.isError && <Alert type="error" message={batch.error instanceof Error ? batch.error.message : '无法读取批次详情'} />}
      {batch.data && <Descriptions bordered column={1} items={Object.entries(batch.data).filter(([key]) => key !== 'records').map(([key, value]) => ({ key, label: batchFieldNames[key] ?? key.replaceAll('_', ' '), children: String(value ?? '—') }))} />}
      {Array.isArray(batch.data?.records) && <Table style={{ marginTop: 16 }} rowKey={(row: AdminRow) => String(row.rank_appearance_id)} dataSource={batch.data.records as AdminRow[]} scroll={{ x: 900 }} pagination={{ pageSize: 10 }} columns={['source_row', 'board_name', 'rank_position', 'captured_at', 'platform_category'].map(field => ({ title: ({ source_row: '源文件行号', board_name: '榜单名称', rank_position: '排名', captured_at: '采集日期', platform_category: '平台分类' } as Record<string, string>)[field], dataIndex: field }))} />}
    </Drawer>
  </AdminPageShell>
}
