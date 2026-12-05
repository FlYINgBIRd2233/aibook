import { Outlet } from 'react-router-dom'
export function UserLayout() {
  return <div className="user-workspace"><main className="user-main-content"><Outlet /></main></div>
}
