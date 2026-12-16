/** Environment choice, not an authorization check. Native IPC still validates each call. */
export function isDesktopRenderer(): boolean {
  return typeof window !== 'undefined' && window.location.protocol === 'guet:'
}

/** A legacy Web endpoint was intentionally unavailable to this local renderer. */
export class DesktopWebServiceUnavailableError extends Error {
  readonly code = 'DESKTOP_WEB_SERVICE_UNAVAILABLE'
  constructor(message: string) {
    super(message)
    this.name = 'DesktopWebServiceUnavailableError'
  }
}
