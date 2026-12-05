import { useLocation } from 'react-router-dom'
import { EmptyState } from './EmptyState'

export function PlaceholderPage({ title, workspace }: { title: string; workspace: 'user' | 'admin' }) {
  const location = useLocation()
  const is404 = title === '页面不存在'
  return <div className="page-wrap"><div className="page-heading"><div><p className="eyebrow">{workspace === 'user' ? 'NOVELSCOPE · 创作空间' : 'NOVELSCOPE · 管理空间'}</p><h1>{title}</h1></div>{!is404 && <span className="phase-badge">基础框架</span>}</div><section className="content-card"><EmptyState title={is404 ? '找不到这个页面' : `${title}页面已就绪`} description={is404 ? `当前地址 ${location.pathname} 不属于已配置页面。` : '此处为 Phase 10 工程骨架占位。业务功能将在后续阶段接入。'} />{is404 && <a className="button button-primary" href="/user/market">回到市场分析</a>}</section></div>
}
