// 以 zh-CN 为唯一事实来源推导出消息结构，en-US 按它校验键集。
import type zhCN from './zh-CN'

export type MessageSchema = typeof zhCN
export type Locale = 'zh-CN' | 'en-US'
