// Kept only in memory; refreshed by the authenticated /auth/me endpoint.
let csrfToken = ''

export function setCsrfToken(value: string) { csrfToken = value }
export function getCsrfToken() { return csrfToken }
