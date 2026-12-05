import { Alert, Card, Col, Row, Statistic, Table } from 'antd'
import { useQuery } from '@tanstack/react-query'
import { apiFetch } from '../../../shared/api/client'
import { AdminPageShell } from '../components/AdminPageShell'
import type { AdminRow } from '../types/admin'

export function TasksPage(){
 const q=useQuery({queryKey:['admin-tasks-v14'],queryFn:async({signal})=>{const [overview,batches]=await Promise.all([apiFetch<{scale?:{work_count?:number;latest_update?:string}}>('/api/v1/dashboard/phase3',{signal}),apiFetch<{items?:AdminRow[]}>('/api/v1/classification/batches',{signal})]);return {overview,batches:batches.items??[]}},retry:false})
 return <AdminPageShell title="数据采集状态" note="展示真实导入批次与数据库更新时间；不伪造不可用的采集任务状态。" loading={q.isLoading} error={q.error} retry={()=>void q.refetch()}>{q.data&&<><Row gutter={16}><Col xs={24} md={8}><Card><Statistic title="作品总量" value={Number(q.data.overview.scale?.work_count??0)}/></Card></Col><Col xs={24} md={8}><Card><Statistic title="最近更新时间" value={String(q.data.overview.scale?.latest_update??'—')}/></Card></Col><Col xs={24} md={8}><Card><Statistic title="导入批次" value={q.data.batches.length}/></Card></Col></Row><Alert style={{marginTop:16}} type="warning" showIcon message="采集任务启动/运行接口当前已退役" description="后端 /api/v1/tasks 与 /api/v1/crawl-tasks 返回 410，因此此处只展示已有真实数据，不提供虚假的任务状态或启动操作。"/><Card title="最近导入批次" style={{marginTop:16}}><Table rowKey="batch_id" dataSource={q.data.batches.slice(0,20)} pagination={false} columns={[{title:'批次',dataIndex:'batch_id'},{title:'平台',dataIndex:'platform'},{title:'采集时间',dataIndex:'captured_at'},{title:'导入时间',dataIndex:'completed_at'},{title:'成功',dataIndex:'success_count'},{title:'失败',dataIndex:'failed_count'},{title:'状态',dataIndex:'status'}]}/></Card></>}</AdminPageShell>
}
