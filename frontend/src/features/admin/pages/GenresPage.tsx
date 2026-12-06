import { Card, Tag, Typography } from 'antd'
import { useQuery } from '@tanstack/react-query'
import { apiFetch, ApiError } from '../../../shared/api/client'
import { AdminPageShell } from '../components/AdminPageShell'
import { useAdminChannel } from '../channelStore'
import type { MappingData } from '../types/admin'

type Categories = { channel: string; mapping_version: string; genres: string[]; items: Array<{ unified_subcategory_id: string; genre: string; display_name: string; mapping_status: string }>; unmapped_source_categories: Array<{ genre: string | null; platform: string; original_category: string; mapping_status: string }> }
const platformNames: Record<string, string> = { fanqie: '番茄小说', qidian: '起点中文网', qimao: '七猫小说', jjwxc: '晋江文学城' }
const status = (value: string): [string, 'success' | 'warning' | 'default'] => value === 'mapped' ? ['已配置映射', 'success'] : value === 'unmapped_passthrough' ? ['原类直通', 'default'] : value === 'topic_pending' ? ['待确认', 'warning'] : ['未配置', 'default']

export function GenresPage() {
  const channel = useAdminChannel()
  const query = useQuery({
    queryKey: ['admin-category-mapping-v17', channel], retry: false,
    queryFn: async ({ signal }) => {
      const [m, categories] = await Promise.all([
        apiFetch<{ mapping: MappingData; mapping_version: string }>('/api/v1/admin/category-mapping', { signal }),
        apiFetch<Categories>(`/api/v1/writing/categories?channel=${channel}&include_unmapped=true`, { signal }),
      ])
      return { mapping: m.mapping, categories, version: m.mapping_version }
    },
  })
  const pageError = query.error instanceof ApiError && query.error.status === 503 ? new Error('分类映射配置暂不可用，请检查后端后重试。') : query.error
  const groups = query.data?.mapping.channels[channel]?.groups ?? []
  const genres = [...new Set(groups.map(group => group.genre))]
  return <AdminPageShell title="跨平台题材映射" note="将不同平台的原始题材分类归并至统一分类体系，保留各平台原始分类信息，为跨平台作品统计与题材分析提供统一口径。" loading={query.isLoading} error={pageError} retry={() => void query.refetch()}>
    {query.data && <>
      <Typography.Title level={4} className="taxonomy-current-heading">{channel === 'male' ? '男频' : '女频'}题材映射</Typography.Title>
      <div className="taxonomy-genre-grid">{genres.map(genre => {
        const genreGroups = groups.filter(group => group.genre === genre)
        return <Card className="taxonomy-genre-card" key={genre} title={genre}>
          <div className="taxonomy-subcategory-grid">{genreGroups.map(group => {
            const [label, color] = status(group.mapping_status)
            return <article className="taxonomy-subcategory" key={group.unified_subcategory_id}>
              <div className="taxonomy-subcategory-title"><Typography.Text strong>{group.display_name}</Typography.Text><Tag color={color}>{label}</Tag></div>
              <Typography.Text className="taxonomy-id" type="secondary">{group.unified_subcategory_id}</Typography.Text>
              {group.source_categories.length ? <div className="taxonomy-sources">{group.source_categories.map((source, index) => <div className="taxonomy-source-row" key={`${source.platform}:${source.original_category}:${index}`}><Tag>{platformNames[source.platform] ?? source.platform}</Tag><Typography.Text>{source.original_category}</Typography.Text></div>)}</div> : <Typography.Text type="secondary">暂无关联平台原始分类</Typography.Text>}
            </article>
          })}</div>
        </Card>
      })}</div>
      <Typography.Text className="taxonomy-version" type="secondary">映射规则版本：{query.data.version}</Typography.Text>
    </>}
  </AdminPageShell>
}
