import type { MessageSchema } from '../types'
import common from './common'
import auth from '../../features/auth/locales/en-US'
import chat from '../../features/chat/locales/en-US'
import campus from '../../features/campus/locales/en-US'
import presentation from '../../features/presentation/locales/en-US'
import profile from '../../features/profile/locales/en-US'
import admin from '../../features/admin/locales/en-US'
import adminDocs from '../../features/admin/catalog/locales/en-US'
import adminReview from '../../features/admin/review/locales/en-US'
import adminStaging from '../../features/admin/review/locales/en-US-staging'
import portal from '../../features/campus/portal/locales/en-US'

// 显式标注 MessageSchema：en-US 少一个键或多一个键都会在 vue-tsc 阶段报错，
// 语言文件不会静默漂移。
const enUS: MessageSchema = { common, auth, chat, campus, portal, presentation, profile, admin, adminDocs, adminReview, adminStaging }

export default enUS
