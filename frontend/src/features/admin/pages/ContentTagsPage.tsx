import { Segmented, Space } from 'antd'
import { useEffect } from 'react'
import { useSearchParams } from 'react-router-dom'
import { AdminPageShell } from '../components/AdminPageShell'
import { UnifiedContentTagsOverview } from './UnifiedContentTagsOverview'
import { resolveContentTagFilters, type ContentTagSource } from './contentTagFilters'
import { useAdminChannel } from '../channelStore'

const sourceOptions = [
  { value: 'all', label: '全部来源' },
  { value: 'author', label: '作者自标' },
  { value: 'platform', label: '平台原始' },
  { value: 'new', label: '新增标签' },
]
type Source = ContentTagSource

export function ContentTagsPage() {
  const [params, setParams] = useSearchParams()
  const { source } = resolveContentTagFilters(params.get('source'), null)
  const gender = useAdminChannel()
  const select = (next: Source) => setParams({ ...(gender !== 'male' ? { gender } : {}), ...(next !== 'all' ? { source: next } : {}) }, { preventScrollReset: true })
  const visibleParams = new URLSearchParams(params)
  if (visibleParams.has('gender')) visibleParams.delete('gender')
  useEffect(() => {
    if (params.has('gender')) setParams(visibleParams, { replace: true, preventScrollReset: true })
  }, [params, setParams])

  return <AdminPageShell title="内容标签管理" note="按作品性别查看内容标签。来源记录、原文和审核状态分别保留；频道切换不会合并记录。">
    <Space className="content-tag-source-filter" align="center" wrap>
      <span>来源筛选</span>
      <Segmented aria-label="内容标签来源筛选" value={source} onChange={next => select(next as Source)} options={sourceOptions} />
    </Space>
    <UnifiedContentTagsOverview key={`${gender}:${source}`} source={source} gender={gender} />
  </AdminPageShell>
}
