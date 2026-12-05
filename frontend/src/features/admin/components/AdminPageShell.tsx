import { Alert, Button, Card, Typography } from 'antd'
import type { ReactNode } from 'react'
import { ApiError } from '../../../shared/api/client'

export function AdminPageShell({ title, note, loading, error, retry, children, embedded = false }: {
  title: string; note?: string; loading?: boolean; error?: unknown; retry?: () => void; children?: ReactNode; embedded?: boolean
}) {
  if (embedded) return <>{loading && <Card loading />}{Boolean(error) && <Alert type="error" showIcon message="数据读取失败" description={error instanceof ApiError ? error.message : String(error)} action={retry ? <Button onClick={retry}>重试</Button> : undefined} />}{children}</>
  return <main className="admin-page"><header className="admin-page-heading"><div><Typography.Text type="secondary">NOVELSCOPE · 管理工作空间</Typography.Text><Typography.Title level={2}>{title}</Typography.Title>{note && <Typography.Paragraph type="secondary">{note}</Typography.Paragraph>}</div></header>
    {loading && <Card loading />}{Boolean(error) && <Alert type="error" showIcon message="数据读取失败" description={error instanceof ApiError ? error.message : String(error)} action={retry ? <Button onClick={retry}>重试</Button> : undefined} />}{children}
  </main>
}
