import { lazy, Suspense } from 'react'
import { Navigate, useLocation } from 'react-router-dom'

const OverviewPage = lazy(() => import('./pages/OverviewPage').then(module => ({ default: module.OverviewPage })))
const WorksPage = lazy(() => import('./pages/WorksPage').then(module => ({ default: module.WorksPage })))
const GenresPage = lazy(() => import('./pages/GenresPage').then(module => ({ default: module.GenresPage })))
const OriginalCategoriesPage = lazy(() => import('./pages/OriginalCategoriesPage').then(module => ({ default: module.OriginalCategoriesPage })))
const OriginalTagsPage = lazy(() => import('./pages/OriginalTagsPage').then(module => ({ default: module.OriginalTagsPage })))
const StandardFeaturesPage = lazy(() => import('./pages/StandardFeaturesPage').then(module => ({ default: module.StandardFeaturesPage })))
const ImportsPage = lazy(() => import('./pages/ImportsPage').then(module => ({ default: module.ImportsPage })))
const ExportsPage = lazy(() => import('./pages/ExportsPage').then(module => ({ default: module.ExportsPage })))
const TasksPage = lazy(() => import('./pages/TasksPage').then(module => ({ default: module.TasksPage })))

export function AdminPage() {
  const page = useLocation().pathname.split('/').filter(Boolean).at(-1) ?? 'overview'
  const pageElement = page === 'overview' ? <OverviewPage />
    : page === 'works' ? <WorksPage />
      : page === 'genres' ? <GenresPage />
        : page === 'original-categories' ? <OriginalCategoriesPage />
          : page === 'original-tags' ? <OriginalTagsPage />
            : page === 'standard-features' ? <StandardFeaturesPage />
              : page === 'imports' ? <ImportsPage />
                : page === 'exports' ? <ExportsPage />
                  : page === 'tasks' ? <TasksPage />
                    : null
  if (pageElement) return <Suspense fallback={<div className="loading-state">正在加载…</div>}>{pageElement}</Suspense>
  return <Navigate to="/admin/overview" replace />
}
