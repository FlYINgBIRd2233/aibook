import { useEffect } from 'react'
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'

const defaults = { user: '/user/market', admin: '/admin/overview' }

export function WorkspaceLayout() {
  const location = useLocation()
  const navigate = useNavigate()
  const workspace = location.pathname.startsWith('/admin') ? 'admin' : 'user'
  useEffect(() => { localStorage.setItem('novelscope.workspace', workspace) }, [workspace])
  function switchSpace(next: 'user' | 'admin') {
    const saved = localStorage.getItem(`novelscope.last.${next}`)
    navigate(saved?.startsWith(`/${next}/`) ? saved : defaults[next])
  }
  useEffect(() => {
    if (location.pathname.startsWith('/user/') || location.pathname.startsWith('/admin/')) {
      localStorage.setItem(`novelscope.last.${workspace}`, location.pathname + location.search)
    }
  }, [location.pathname, location.search, workspace])
  return <div className={`app-shell theme-${workspace}`}>
    <header className="topbar">
      <button className="brand" onClick={() => switchSpace(workspace)} aria-label="NovelScope 首页"><span className="brand-mark">N</span><span>NovelScope</span></button>
      {workspace === 'user' && <nav className="user-topnav" aria-label="用户导航">
        <div className="user-nav-links">
          <WorkspaceNavLink to="/user/market">市场分析</WorkspaceNavLink>
          <WorkspaceNavLink to="/user/create">创作工作台</WorkspaceNavLink>
          <WorkspaceNavLink to="/user/works">我的作品</WorkspaceNavLink>
          <WorkspaceNavLink to="/user/history">创作历史</WorkspaceNavLink>
        </div>
      </nav>}
      {workspace === 'admin' && <span className="topbar-note">NovelScope · 数据工作台</span>}
      <div className="space-switch" aria-label="工作空间切换">
        <button className={workspace === 'user' ? 'selected' : ''} onClick={() => switchSpace('user')}>创作空间</button>
        <button className={workspace === 'admin' ? 'selected' : ''} onClick={() => switchSpace('admin')}>管理空间</button>
      </div>
    </header>
    <Outlet />
  </div>
}

export function WorkspaceNavLink({ to, children }: { to: string; children: React.ReactNode }) {
  return <NavLink to={to} className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`}>{children}</NavLink>
}
