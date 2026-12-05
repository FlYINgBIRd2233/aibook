import { Segmented, Space } from 'antd'
import { useSearchParams } from 'react-router-dom'
import { AdminPageShell } from '../components/AdminPageShell'
import { UnifiedContentTagsOverview } from './UnifiedContentTagsOverview'
import { resolveContentTagFilters, type ContentTagSource } from './contentTagFilters'

const sourceOptions = [
  { value: 'all', label: '全部来源' },
  { value: 'author', label: '作者自标' },
  { value: 'platform', label: '平台原始' },
  { value: 'new', label: '新增标签' },
]
type Source = ContentTagSource

export function ContentTagsPage() {
  const [params, setParams] = useSearchParams()
  const { source, gender } = resolveContentTagFilters(params.get('source'), params.get('gender'))
  const select = (next: Source) => setParams({ ...(gender !== 'male' ? { gender } : {}), ...(next !== 'all' ? { source: next } : {}) }, { preventScrollReset: true })
  const selectGender = (next: string | number) => {
    const nextGender = String(next)
    setParams({ ...(nextGender !== 'male' ? { gender: nextGender } : {}), ...(source !== 'all' ? { source } : {}) }, { preventScrollReset: true })
  }

  return <AdminPageShell title="内容标签管理" note="按作品性别查看内容标签。来源记录、原文和审核状态分别保留；频道切换不会合并记录。">
    <Space className="content-tag-channel-filter" align="center" wrap>
      <span>作品频道</span>
      <Segmented aria-label="内容标签作品频道" value={gender} onChange={selectGender} options={[{ value: 'male', label: '男频' }, { value: 'female', label: '女频' }]} />
    </Space>
    <Space className="content-tag-source-filter" align="center" wrap>
      <span>来源筛选</span>
      <Segmented aria-label="内容标签来源筛选" value={source} onChange={next => select(next as Source)} options={sourceOptions} />
    </Space>
    <UnifiedContentTagsOverview key={`${gender}:${source}`} source={source} gender={gender} />
  </AdminPageShell>
}
