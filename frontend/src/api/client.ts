// api/client.ts —— axios 实例 + CSRF 拦截器 + 统一 {error} 归一（文案走 locales）
import axios from 'axios'
import { getCsrfToken, setCsrfToken } from '@/api/csrf'
import { currentLocale, t } from '@/locales'
import { DesktopWebServiceUnavailableError, isDesktopRenderer } from '@/app/runtime-mode'

const api = axios.create({ baseURL: '/api', timeout: 30000 })

api.interceptors.request.use((config) => {
  // Legacy Web features share their real components on desktop, not their
  // authenticated server transport. Desktop capabilities use a separate,
  // operation-specific IPC and never forward this URL, headers or body.
  if (isDesktopRenderer()) {
    throw new DesktopWebServiceUnavailableError(currentLocale() === 'en-US'
      ? 'This action needs the Web service. No request was sent.'
      : '这项操作需要网页服务，本机没有发送请求。')
  }
  if (!['get', 'head', 'options'].includes((config.method || 'get').toLowerCase())) {
    const token = getCsrfToken()
    if (token) config.headers['X-CSRF-Token'] = token
  }
  return config
})

api.interceptors.response.use(
  (res) => res,
  (err) => {
    if (err instanceof DesktopWebServiceUnavailableError) return Promise.reject(err)
    const detail = typeof err.response?.data?.detail === 'string' ? err.response.data.detail : ''
    const msg = err.response?.data?.error || detail || (
      err.code === 'ECONNABORTED' ? t('common.error.timeout') :
      err.code === 'ERR_CANCELED' ? t('common.error.canceled') :
      !err.response ? t('common.error.network') :
      err.response.status === 403 ? t('common.error.forbidden') :
      t('common.error.server')
    )
    if (err.response?.status === 401) {
      setCsrfToken('')
      if (location.pathname !== '/login') location.href = '/login'
    }
    return Promise.reject(new Error(msg))
  }
)

export default api
