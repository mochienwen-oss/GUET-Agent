// auth —— 登录、学校统一身份认证、重认证
export default {
  title: '登录',
  subtitle: {
    school: '使用学校统一身份认证账号登录',
    admin: '使用管理员账号登录',
  },
  tab: {
    school: '学校账号',
    admin: '管理员',
  },
  field: {
    username: '学号 / 工号',
    usernameAdmin: '管理员账号',
    password: '密码',
    captcha: '学校验证码',
    code: '验证码',
  },
  placeholder: {
    username: '请输入学号或工号',
    password: '请输入密码',
    captcha: '请输入图中字符',
  },
  captcha: {
    refresh: '换一张验证码',
    alt: '点击更换验证码',
  },
  code: {
    send: '发送验证码',
    resendIn: '{s}s 后可重发',
    sent: '验证码已发送',
    channel: '{channel}验证码',
    sendFailed: '学校验证码发送失败',
  },
  password: {
    show: '显示密码',
    hide: '隐藏密码',
  },
  submit: {
    idle: '登录',
    busy: '请稍候…',
  },
  modal: {
    aria: '学校账号登录',
    close: '关闭登录',
    brand: '学校账号登录',
    back: '返回重新登录',
    codePlaceholder: '请输入学校验证码',
    captchaPlaceholder: '请输入图中验证码',
    foot: '密码只用于学校统一身份认证，SAI 不保存密码。',
    captchaFailed: '获取验证码失败',
    failed: '登录失败',
    resuming: '正在用上次的登录状态恢复…',
    resumeFailed: '没能复用上次的登录状态，请输入密码继续。',
  },
  aside: {
    kicker: 'SAI · 校园智能助手',
    title: '让校园规则、课表与文档工作在同一张案头展开。',
    fact1: '依据校内正式文件作答，逐条标明文档名称、节次与页码',
    fact2: '接入教务与教学平台，同步本周课表、空闲教室与截止待办',
    fact3: '支持表格整理分析与多轮协作生成演示文稿',
    note: '桂林电子科技大学 · 人工智能学院工作台',
  },
  preview: {
    action: '预览模式（无需后端）',
    user: '预览用户',
  },
  error: {
    missingCredentials: '请输入账号和密码',
    missingCaptcha: '请输入学校验证码',
    missingCode: '请输入学校动态验证码',
    expiredChallenge: '登录请求已失效，请重新提交',
  },
  logout: {
    title: '退出登录',
    confirm: '确定要退出当前账号吗？',
  },
}
