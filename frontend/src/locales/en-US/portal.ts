// portal —— announcements & todos from the teaching platform (read-only)
export default {
  title: 'Announcements & todos',
  open: 'Open announcements and todos',
  section: {
    todos: 'To-dos',
    bulletins: 'Course announcements',
  },
  empty: {
    todos: 'Nothing to do',
    bulletins: 'No announcements',
  },
  state: {
    idle: 'Not connected',
    connecting: 'Connecting…',
    live: 'Live',
    offline: 'Reconnecting…',
    expired: 'Session expired',
    needLogin: 'Sign-in needed',
    needMfa: 'Verification needed',
  },
  hint: {
    needLogin: 'Sign in to your school account to read announcements and todos (read-only).',
    needMfa: 'The teaching platform requires multi-factor authentication. Verify once and the school will remember this device.',
    login: 'Sign in to school account',
    lastSync: 'Updated {time}',
    never: 'Not synced yet',
  },
  time: {
    today: 'Today',
    tomorrow: 'Tomorrow',
    yesterday: 'Yesterday',
  },
  due: {
    soon: 'Due soon',
    overdue: 'Overdue',
  },
  badge: {
    open: '{n} new reminders',
  },
  error: {
    load: 'Could not load. Check your network or school session.',
    retry: 'Reload',
  },
  mfa: {
    action: 'Verify',
    title: 'Teaching platform verification',
    intro: 'The school requires multi-factor authentication for the teaching platform, so silent sign-in was blocked. Verify once with an SMS code and trust this device; announcements and todos will then load automatically.',
    channel: 'A code was sent to the phone bound to {account} ({channel}).',
    channelUnknown: 'A code was sent. Check the phone bound to your school account.',
    channelFallback: 'SMS',
    resend: 'Resend code',
    resendIn: 'Resend in {s}s',
    code: 'Verification code',
    codePlaceholder: 'Enter the numeric code from the SMS',
    submit: 'Verify and trust this device',
    cancel: 'Cancel',
    invalid: 'Enter the 4–8 digit code',
    failed: 'Verification did not complete. Try again.',
    note: 'The code is issued by the school identity provider: we never store it, and we never perform school actions for you.',
  },
  a11y: {
    panel: 'Announcements and todos panel',
  },
}
