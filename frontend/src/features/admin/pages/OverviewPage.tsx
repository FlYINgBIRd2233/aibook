import { Alert, Card, Col, Row, Statistic, Table } from 'antd'
import { useQuery } from '@tanstack/react-query'
import { apiFetch } from '../../../shared/api/client'
import { AdminPageShell } from '../components/AdminPageShell'
import type { AdminRow } from '../types/admin'

type Mapping = { channels?: Record<string, { groups?: Array<{ genre: string }> }> }
type Dashboard = { scale?: { work_count?: number; latest_update?: string; platforms?: AdminRow[] } }
type Catalog = { male?: { total?: number; classified?: number; pending?: number }; female?: { total?: number; classified?: number; pending?: number }; unknown?: { total?: number; classified?: number; pending?: number } }
type GenreStats = { category_l1?: AdminRow[] }
type FeatureOverview = { standard_concept_count?: number }
type MappingResponse = { mapping: Mapping; mapping_version: string }
const dateOnly = (value?: string) => value ? value.slice(0, 10) : '—'

export function OverviewPage() {
  const query = useQuery({ queryKey: ['admin-overview-v17c'], queryFn: async ({ signal }) => {
    const [dashboard, catalog, genres, features, batches, mapping] = await Promise.all([
      apiFetch<Dashboard>('/api/v1/dashboard/phase3', { signal }),
      apiFetch<Catalog>('/api/v1/classification/catalog', { signal }),
      apiFetch<GenreStats>('/api/v1/analysis/genres?gender=%E7%94%B7%E9%A2%91', { signal }),
      apiFetch<FeatureOverview>('/api/v1/analysis/standard-features/overview?mode=formal', { signal }).then(value => ({ value })).catch(error => ({ error })),
      apiFetch<{ items: AdminRow[] }>('/api/v1/classification/batches', { signal }),
      apiFetch<MappingResponse>('/api/v1/admin/category-mapping', { signal }).then(value => ({ value })).catch(error => ({ error })),
    ])
    return { dashboard, catalog, genres, features: 'value' in features ? features.value : undefined, featureError: 'error' in features ? features.error : undefined,
      batches: batches.items ?? [], mapping: 'value' in mapping ? mapping.value.mapping : undefined,
      mappingError: 'error' in mapping ? mapping.error : undefined }
  }, retry: false })
  const scale = query.data?.dashboard.scale ?? {}
  const catalog = query.data?.catalog
  const male = catalog?.male
  const female = catalog?.female
  const unknown = catalog?.unknown
  const maleGenreCount = new Set(query.data?.mapping?.channels?.male?.groups?.map(group => group.genre) ?? []).size
  const femaleGenreCount = new Set(query.data?.mapping?.channels?.female?.groups?.map(group => group.genre) ?? []).size
  const genreTotal = maleGenreCount + femaleGenreCount
  return <AdminPageShell title="数据总览" note="展示正式数据库、分类、标准特征和导入批次的真实状态。" loading={query.isLoading} error={query.error} retry={() => void query.refetch()}>
    {query.data && <>
      {query.data.mappingError && <Alert type="warning" showIcon message="统一题材映射未配置或不可读取" description="数据库作品、平台分布和分类统计仍可用；恢复权威映射配置后可显示统一题材数量。" style={{ marginBottom: 16 }} />}
      {query.data.featureError && <Alert type="warning" showIcon message="标准特征统计暂不可用" description="其余数据库统计已正常加载。" style={{ marginBottom: 16 }} />}
      <Row gutter={[16, 16]}>
        {[
          ['作品总量', scale.work_count ?? '—'],
          ['男频作品', male?.total ?? '—'],
          ['女频作品', female?.total ?? '—'],
          ['未分类作品', unknown?.total ?? '—'],
          ['统一题材', query.data.mapping ? genreTotal : '—'],
          ['标准特征', query.data.features?.standard_concept_count ?? '—'],
          ['最近更新', dateOnly(scale.latest_update)],
        ].map(([label, value]) => <Col xs={12} md={8} xl={4} key={String(label)}><Card><Statistic title={String(label)} value={value} /></Card></Col>)}
      </Row>
      <Row gutter={[16, 16]} style={{ marginTop: 16 }}>
        <Col xs={24} xl={12}><Card title="平台数据"><Table rowKey="platform_code" pagination={false} dataSource={scale.platforms ?? []} columns={[{ title: '平台', dataIndex: 'platform_name' }, { title: '作品数', dataIndex: 'work_count' }, { title: '占比', dataIndex: 'share' }]} /></Card></Col>
        <Col xs={24} xl={12}><Card title="男频题材"><Table rowKey="name" pagination={{ pageSize: 8 }} dataSource={query.data.genres.category_l1 ?? []} columns={[{ title: '题材', dataIndex: 'name' }, { title: '作品数', dataIndex: 'work_count' }, { title: '占比', dataIndex: 'share' }]} /></Card></Col>
      </Row>
      <Card title="最近导入批次" style={{ marginTop: 16 }}><Table rowKey="batch_id" pagination={false} dataSource={query.data.batches.slice(0, 8)} columns={[{ title: '批次', dataIndex: 'batch_id' }, { title: '平台', dataIndex: 'platform' }, { title: '文件', dataIndex: 'file_name' }, { title: '完成时间', dataIndex: 'completed_at' }, { title: '成功', dataIndex: 'success_count' }, { title: '失败', dataIndex: 'failed_count' }]} /></Card>
    </>}
  </AdminPageShell>
}
