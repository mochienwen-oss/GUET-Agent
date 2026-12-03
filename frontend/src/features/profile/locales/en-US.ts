import school from '../../auth/locales/en-US-school'
import notifications from '../../notifications/locales/en-US'
import memory from '../../memory/locales/en-US'

import type { MessageSchema } from '../../../locales/types'

const profile: MessageSchema['profile'] = {
  title: 'Profile',
  subtitle: 'Account details, appearance preferences and usage.',
  head: { sub: 'Manage your account and how SAI behaves' },
  index: { label: 'On this page' },
  section: {
    identity: 'Identity',
    school: 'Campus account',
    email: 'Email notifications',
    emailDelivery: 'Email delivery',
    memory: 'Long-term memory',
    look: 'Appearance',
    data: 'Sessions and sign-in',
    about: 'About',
  },
  field: {
    name: 'Nickname',
    account: 'Sign-in account',
    role: 'Identity',
    method: 'Sign-in method',
    session: 'Session state',
    services: 'Campus services',
    reauth: 'Re-authenticate',
    theme: 'Theme',
    effective: 'Currently in effect',
    conversations: 'Conversations',
    logout: 'Sign out',
    version: 'Version',
    privacy: 'Privacy',
    memory: 'About memory',
  },
  role: { admin: 'Administrator', user: 'Campus user' },
  name: {
    edit: 'Edit',
    save: 'Save',
    cancel: 'Cancel',
    placeholder: 'Enter a nickname',
    failed: 'Could not save the nickname',
  },
  avatar: {
    upload: 'Change avatar',
    remove: 'Remove avatar',
    restore: 'Reset avatar',
    hint: 'JPG / PNG, 256×256 or larger recommended',
    tooLarge: 'The image must be smaller than 2 MB',
    failed: 'Could not update the avatar',
    uploadFailed: 'Could not upload the avatar',
    removeFailed: 'Could not change the avatar',
  },
  school,
  ...notifications,
  memory,
  look: {
    light: 'Light',
    dark: 'Dark',
    system: 'System',
    effective: '{theme}',
    lightName: 'Light',
    darkName: 'Dark',
  },
  data: {
    unit: 'conversations',
    logoutHint: 'Clears the sign-in state stored on this device',
  },
  about: {
    versionValue: 'GUET · SAI v1.4',
    privacy: 'Privacy',
    privacyValue: 'SAI does not store your campus password. Campus session credentials are encrypted on the server for up to three days.',
    memory: 'About memory',
    memoryValue: 'Long-term memory is used only to personalise answers and can be deleted above at any time; campus policy text never enters memory.',
  },
  footer: 'GUET · SAI v1.4',
  logout: {
    title: 'Sign out',
    hint: 'You will need to sign in with your campus account again to keep asking.',
    action: 'Sign out',
  },
}

export default profile
