import { defineStore } from 'pinia'
import api from '@/api/client'
import { setCsrfToken } from '@/api/csrf'
import { disableDevMock } from '@/mock/devMock'

export interface User {
  id: number
  username: string
  name: string
  role: string
  avatar?: string | null
}

export interface SchoolReauth {
  reauth_required: true
  challenge_id: string
  channel: string
  can_send_code: boolean
}

export const useAuthStore = defineStore('auth', {
  state: () => ({ user: null as User | null, sessionMarker: '', restored: false }),
  getters: {
    isLoggedIn: (s) => !!s.user,
    isAdmin: (s) => s.user?.role === 'admin',
  },
  actions: {
    // Marker is UI state only; it is not a credential and is never sent as one.
    setAuth(marker: string, user: User) {
      this.user = user
      this.sessionMarker = marker || `${user.id}-${Date.now()}-${Math.random()}`
      this.restored = true
      localStorage.removeItem('token')
      localStorage.removeItem('user')
    },
    clear() {
      this.user = null
      this.sessionMarker = ''
      this.restored = true
      setCsrfToken('')
      localStorage.removeItem('token')
      localStorage.removeItem('user')
      disableDevMock()
    },
    async restore() {
      if (this.restored) return
      try {
        const { data } = await api.get<User & { csrf_token: string }>('/auth/me')
        const { csrf_token, ...user } = data
        setCsrfToken(csrf_token)
        this.setAuth('', user)
      } catch {
        this.clear()
      }
    },
    async login(username: string, password: string) {
      const { data } = await api.post('/auth/login', { username, password })
      setCsrfToken(data.csrf_token)
      this.setAuth('', data.user)
    },
    async schoolChallenge(username: string) {
      const res = await api.post('/auth/school/challenge', { username })
      return res.data as { challenge_id: string; captcha_required: boolean; captcha_image: string | null }
    },
    async schoolLogin(username: string, password: string, challengeId: string, captcha: string, reauthCode = '') {
      const { data } = await api.post('/auth/school/login', {
        username, password, challenge_id: challengeId, captcha, reauth_code: reauthCode,
      })
      if (data.reauth_required === true) return data as SchoolReauth
      setCsrfToken(data.csrf_token)
      this.setAuth('', data.user)
      localStorage.setItem('sai_school_user', username.trim())
      return null
    },
    /** 用后端落盘的学校票据恢复登录；失败时静默返回 false，由调用方回退到密码登录。 */
    async resumeSchool(username: string) {
      try {
        const { data } = await api.post('/auth/school/resume', { username })
        setCsrfToken(data.csrf_token)
        this.setAuth('', data.user)
        localStorage.setItem('sai_school_user', username.trim())
        return true
      } catch {
        return false
      }
    },
    async sendSchoolReauthCode(username: string, challengeId: string) {
      await api.post('/auth/school/reauth-code', { username, challenge_id: challengeId })
    },
    async updateProfile(name: string) {
      const res = await api.patch('/auth/profile', { name })
      this.setAuth(this.sessionMarker, res.data)
    },
    async updateAvatar(file: File) {
      const data = new FormData()
      data.append('file', file)
      const res = await api.put('/auth/profile/avatar', data)
      this.setAuth(this.sessionMarker, res.data)
    },
    async removeAvatar() {
      const res = await api.delete('/auth/profile/avatar')
      this.setAuth(this.sessionMarker, res.data)
    },
    async logout() {
      try { await api.post('/auth/logout') } catch { /* Local UI still closes. */ }
      localStorage.removeItem('sai_school_user')
      this.clear()
    },
  },
})
