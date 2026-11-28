import type { MessageSchema } from '../types'
import common from './common'
import auth from './auth'
import chat from './chat'
import campus from './campus'
import presentation from './presentation'
import profile from './profile'
import admin from './admin'
import adminDocs from './adminDocs'
import adminReview from './adminReview'
import adminStaging from './adminStaging'
import portal from './portal'

// 显式标注 MessageSchema：en-US 少一个键或多一个键都会在 vue-tsc 阶段报错，
// 语言文件不会静默漂移。
const enUS: MessageSchema = { common, auth, chat, campus, portal, presentation, profile, admin, adminDocs, adminReview, adminStaging }

export default enUS
