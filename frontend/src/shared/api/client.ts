export class ApiError extends Error {
  constructor(message: string, public readonly status: number, public readonly details?: unknown) { super(message); this.name = 'ApiError' }
}

const apiBase = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '')

export type ApiRequestOptions = RequestInit & { timeoutMs?: number }

export async function apiFetch<T>(path: string, options: ApiRequestOptions = {}): Promise<T> {
  const controller = new AbortController()
  const timeout = window.setTimeout(() => controller.abort(new DOMException('Request timed out', 'TimeoutError')), options.timeoutMs ?? 15_000)
  const signal = options.signal ? AbortSignal.any([options.signal, controller.signal]) : controller.signal
  try {
    const requestOptions = { ...options }
    delete requestOptions.timeoutMs
    const response = await fetch(`${apiBase}${path.startsWith('/') ? path : `/${path}`}`, { ...requestOptions, signal, headers: { Accept: 'application/json', ...(options.body && !(options.body instanceof FormData) ? { 'Content-Type': 'application/json' } : {}), ...options.headers } })
    const text = await response.text()
    let data: unknown
    try { data = text ? JSON.parse(text) : undefined } catch { data = text }
    if (!response.ok) {
      const message = typeof data === 'object' && data && 'detail' in data ? String(data.detail) : `请求失败（HTTP ${response.status}）`
      throw new ApiError(message, response.status, data)
    }
    return data as T
  } catch (error) {
    if (error instanceof ApiError) throw error
    if (error instanceof DOMException && error.name === 'AbortError' && !options.signal?.aborted) throw new ApiError('请求超时，请稍后重试。', 408, error)
    if (error instanceof DOMException && error.name === 'TimeoutError') throw new ApiError('请求超时，请稍后重试。', 408, error)
    if (error instanceof TypeError) throw new ApiError('无法连接服务，请检查网络后重试。', 0, error)
    throw error
  } finally { window.clearTimeout(timeout) }
}

export const apiStatusMessage = (status: number) => ({ 400: '请求内容无效。', 401: '当前请求未获授权。', 403: '当前操作被拒绝。', 404: '请求的数据不存在。', 409: '数据状态已变化，请刷新后重试。', 422: '数据未通过校验。', 503: '服务暂不可用，请稍后重试。' }[status] ?? (status >= 500 ? '服务发生错误，请稍后重试。' : '请求失败。'))
