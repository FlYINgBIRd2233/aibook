import { lazy, Suspense } from 'react'
import { createBrowserRouter, Navigate } from 'react-router-dom'
import { WorkspaceLayout } from './layouts/WorkspaceLayout'
import { UserLayout } from './layouts/UserLayout'
import { AdminLayout } from './layouts/AdminLayout'
import { PlaceholderPage } from '../shared/ui/PlaceholderPage'
import { RouteError } from './errors/RouteError'
import { EmptyState } from '../shared/ui/EmptyState'

const MarketPage = lazy(() => import('../features/user/market/MarketPage').then(module => ({ default: module.MarketPage })))
const CreatePage = lazy(() => import('../features/user/create/CreatePage').then(module => ({ default: module.CreatePage })))
const MyWorksPage = lazy(() => import('../features/user/works/MyWorksPage').then(module => ({ default: module.MyWorksPage })))
const ReaderPage = lazy(() => import('../features/user/works/ReaderPage').then(module => ({ default: module.ReaderPage })))
const CreationHistoryPage = lazy(() => import('../features/user/works/CreationHistoryPage').then(module => ({ default: module.CreationHistoryPage })))
const ContinueWritingPage = lazy(() => import('../features/user/works/ContinueWritingPage').then(module => ({ default: module.ContinueWritingPage })))
const AdminPage = lazy(() => import('../features/admin/AdminPages').then(module => ({ default: module.AdminPage })))
const ContentTagsPage = lazy(() => import('../features/admin/pages/ContentTagsPage').then(module => ({ default: module.ContentTagsPage })))

function LazyRoute({ children }: { children: React.ReactNode }) {
  return <Suspense fallback={<EmptyState title="正在加载" description="页面内容即将显示" />}>{children}</Suspense>
}

const userRoutes = [
  ['market', '市场分析'], ['create', 'AI生成短文'], ['history', '历史生成'], ['works', '我的作品'],
] as const
const adminRoutes = [
  ['overview', '数据库概览'], ['works', '作品数据库'], ['genres', '跨平台题材映射'],
  ['original-categories', '平台原始分类'], ['original-tags', '原始小标签'],
  ['imports', '数据导入批次'], ['exports', '数据导出'], ['tasks', '数据采集状态'],
] as const

export const router = createBrowserRouter([{
  path: '/', element: <WorkspaceLayout />, errorElement: <RouteError />, children: [
    { index: true, element: <Navigate to="/user/market" replace /> },
    { path: 'user', element: <UserLayout />, children: [
      { index: true, element: <Navigate to="market" replace /> },
      ...userRoutes.map(([path, title]) => ({ path, element: <LazyRoute>{path === 'market' ? <MarketPage /> : path === 'create' ? <CreatePage /> : path === 'works' ? <MyWorksPage /> : path === 'history' ? <CreationHistoryPage /> : <PlaceholderPage title={title} workspace="user" />}</LazyRoute> })),
      { path: 'works/read', element: <LazyRoute><ReaderPage /></LazyRoute> },
      { path: 'works/:workId/continue', element: <LazyRoute><ContinueWritingPage /></LazyRoute> },
      { path: 'works/:workId/read', element: <LazyRoute><ReaderPage /></LazyRoute> },
      { path: 'works/:workId', element: <LazyRoute><ReaderPage /></LazyRoute> },
      { path: 'reader/generated', element: <PlaceholderPage title="本次生成结果" workspace="user" /> },
    ] },
    { path: 'admin', element: <AdminLayout />, children: [
      { index: true, element: <Navigate to="overview" replace /> },
      ...adminRoutes.map(([path]) => ({ path, element: <LazyRoute><AdminPage /></LazyRoute> })),
      { path: 'content-tags', element: <LazyRoute><ContentTagsPage /></LazyRoute> },
      { path: 'standard-features', element: <Navigate to="/admin/content-tags?source=standard" replace /> },
      { path: 'author-self-tags', element: <Navigate to="/admin/content-tags?source=author" replace /> },
      { path: 'works/:workPk', element: <PlaceholderPage title="作品记录详情" workspace="admin" /> },
      { path: 'standard-features/:conceptId', element: <PlaceholderPage title="标准内容概念详情" workspace="admin" /> },
      { path: 'imports/:batchId', element: <PlaceholderPage title="导入批次详情" workspace="admin" /> },
    ] },
    { path: '*', element: <PlaceholderPage title="页面不存在" workspace="user" /> },
  ],
}])
