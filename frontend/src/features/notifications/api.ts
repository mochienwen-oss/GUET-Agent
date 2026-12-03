import api from '@/api/client'

export const mailSources = ['notification', 'todo', 'exam'] as const
export const mailModes = ['scheduled', 'model'] as const
export const mailTemplates = ['compact', 'grouped', 'deadline'] as const

export type MailSource = (typeof mailSources)[number]
export type MailDeliveryStatus = 'pending' | 'sending' | 'retry' | 'sent' | 'failed' | 'unknown' | 'cancelled'

export interface MailDelivery {
  id: string
  trigger: (typeof mailModes)[number] | 'manual'
  status: MailDeliveryStatus
  sources: MailSource[]
  updated_at: string
}

export interface ManualMailResult {
  id: string | null
  sources: Partial<Record<MailSource, 'ok' | 'failed' | 'needs_login'>>
}

export interface EmailPreferences {
  enabled: boolean
  mode: (typeof mailModes)[number]
  send_time: string
  scheduled_sources: Record<MailSource, boolean>
  template: (typeof mailTemplates)[number]
}

export interface EmailNotificationSettings extends EmailPreferences {
  verified_email: string | null
  pending_email: string | null
  mail_ready: boolean
  school_login_required: boolean
}

export function emailPreferences(settings: EmailNotificationSettings): EmailPreferences {
  const { enabled, mode, send_time, scheduled_sources, template } = settings
  return { enabled, mode, send_time, scheduled_sources: { ...scheduled_sources }, template }
}

export async function loadEmailSettings() {
  return (await api.get<EmailNotificationSettings>('/profile/email-notifications')).data
}

export async function saveEmailSettings(settings: EmailPreferences) {
  return (await api.put<EmailNotificationSettings>('/profile/email-notifications', settings)).data
}

export async function requestEmailCode(email: string) {
  return (await api.post<{ pending_email: string; expires_in: number }>(
    '/profile/email-notifications/verification', { email },
  )).data
}

export async function verifyEmailCode(code: string) {
  return (await api.post<EmailNotificationSettings>('/profile/email-notifications/verify', { code })).data
}

export async function loadEmailDeliveries() {
  return (await api.get<MailDelivery[]>('/profile/email-notifications/deliveries')).data
}

export async function sendEmailNow(sources: MailSource[]) {
  return (await api.post<ManualMailResult>('/profile/email-notifications/send', { sources }, { timeout: 120000 })).data
}
