import school from '../../auth/locales/zh-CN-school'
import notifications from '../../notifications/locales/zh-CN'
import memory from '../../memory/locales/zh-CN'

// profile —— 个人中心
export default {
  title: '个人中心',
  subtitle: '账号信息、外观偏好与使用统计。',
  head: {
    sub: '管理你的账号与使用体验',
  },
  index: {
    label: '页面索引',
  },
  section: {
    identity: '身份',
    school: '学校账号',
    email: '邮件通知',
    emailDelivery: '邮件发送',
    memory: '长期记忆',
    look: '外观',
    data: '会话与登录',
    about: '关于',
  },
  field: {
    name: '昵称',
    account: '登录账号',
    role: '身份',
    method: '认证方式',
    session: '会话状态',
    services: '校园服务',
    reauth: '重新认证',
    theme: '主题',
    effective: '当前生效',
    conversations: '对话会话',
    logout: '退出',
    version: '版本',
    privacy: '隐私',
    memory: '记忆说明',
  },
  role: {
    admin: '管理员',
    user: '校园用户',
  },
  name: {
    edit: '修改',
    save: '保存',
    cancel: '取消',
    placeholder: '输入昵称',
    failed: '保存昵称失败',
  },
  avatar: {
    upload: '更换头像',
    remove: '移除头像',
    restore: '恢复默认头像',
    hint: '支持 JPG / PNG，建议 256×256 以上',
    tooLarge: '图片不能超过 2 MB',
    failed: '头像更新失败',
    uploadFailed: '上传头像失败',
    removeFailed: '更换头像失败',
  },
  school,
  ...notifications,
  memory,
  look: {
    light: '浅色',
    dark: '深色',
    system: '跟随系统',
    effective: '{theme}',
    lightName: '浅色',
    darkName: '深色',
  },
  data: {
    unit: '个会话',
    logoutHint: '清除本机保存的登录状态',
  },
  about: {
    versionValue: '桂电 · SAI v1.4',
    privacy: '隐私',
    privacyValue: 'SAI 不保存学校密码。学校登录票据加密保存在服务端，最多保留三天。',
    memory: '记忆说明',
    memoryValue: '长期记忆只用于个性化回答，可在上方随时删除；学校制度条文不会进入记忆。',
  },
  footer: '桂电 · SAI v1.4',
  logout: {
    title: '退出登录',
    hint: '退出后需要重新认证学校账号才能继续提问。',
    action: '退出登录',
  },
}
