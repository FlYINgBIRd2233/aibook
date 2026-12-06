import { Outlet } from 'react-router-dom'
import { WorkspaceNavLink } from './WorkspaceLayout'

const groups = [
  { label: '总览', links: [['/admin/overview', '▦', '数据库概览']] },
  { label: '作品与分类', links: [['/admin/works', '▤', '作品数据库'], ['/admin/genres', '◈', '跨平台题材映射'], ['/admin/original-categories', '⌑', '平台原始分类'], ['/admin/original-tags', '#', '原始小标签'], ['/admin/content-tags', '◇', '内容标签']] },
  { label: '数据管理', links: [['/admin/imports', '⇧', '数据导入批次'], ['/admin/exports', '⇩', '数据导出'], ['/admin/tasks', '◷', '数据采集状态']] },
]
export function AdminLayout() { return <div className="workspace admin-workspace"><aside className="sidebar admin-sidebar">{groups.map(group => <section className="nav-group" key={group.label}><p className="sidebar-label">{group.label}</p>{group.links.map(([to, icon, text]) => <WorkspaceNavLink key={to} to={to}><span className="nav-icon">{icon}</span>{text}</WorkspaceNavLink>)}</section>)}<div className="admin-sidebar-foot">管理工作空间</div></aside><main className="main-content"><Outlet /></main></div> }
