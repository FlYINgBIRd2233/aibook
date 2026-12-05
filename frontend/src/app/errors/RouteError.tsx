import { isRouteErrorResponse, Link, useRouteError } from 'react-router-dom'
import { EmptyState } from '../../shared/ui/EmptyState'

export function RouteError() {
  const error = useRouteError()
  const message = isRouteErrorResponse(error) ? `${error.status} ${error.statusText}` : '页面加载时发生错误。'
  return <main className="route-error"><EmptyState title="暂时无法打开此页面" description={message} /><Link className="button button-primary" to="/user/market">返回市场分析</Link></main>
}
