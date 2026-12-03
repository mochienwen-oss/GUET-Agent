// portal —— 学校教学平台的公告与待办（只读提醒）
export default {
  title: '公告与待办',
  open: '查看公告与待办',
  section: {
    todos: '待办事项',
    bulletins: '课程公告',
  },
  empty: {
    todos: '暂无待办',
    bulletins: '暂无公告',
  },
  state: {
    idle: '未连接',
    connecting: '连接中…',
    live: '实时同步',
    offline: '重连中…',
    expired: '会话已过期',
    // 面板头上的状态直接说人话：缺学校会话就说「待登录」，缺动态码就说「待认证」，
    // 不要用一个笼统的「未连接」把「要点哪里」这件事藏起来。
    needLogin: '待登录',
    needMfa: '待认证',
  },
  hint: {
    needLogin: '读取公告与待办需要先登录学校账号（只读，不会改动学校侧状态）。',
    needMfa: '教学平台要求多因子认证（短信验证码）。完成一次后学校会记住这台设备，之后自动读取。',
    login: '登录学校账号',
    lastSync: '更新于 {time}',
    never: '尚未同步',
  },
  time: {
    today: '今天',
    tomorrow: '明天',
    yesterday: '昨天',
  },
  due: {
    soon: '即将截止',
    overdue: '已截止',
  },
  badge: {
    open: '有 {n} 条新提醒',
  },
  error: {
    load: '读取失败，请检查网络或学校账号登录状态。',
    retry: '重新读取',
  },
  mfa: {
    action: '完成认证',
    title: '教学平台二次认证',
    intro: '学校把教学平台设为需要多因子认证，静默换票因此被拦下。完成一次短信验证码并信任本设备后，公告与待办会自动读取。',
    channel: '验证码已发送到 {account} 绑定的手机（{channel}）。',
    channelUnknown: '验证码已发送，请查看学校绑定的手机。',
    channelFallback: '短信',
    resend: '重新发送',
    resendIn: '{s}s 后可重发',
    code: '动态验证码',
    codePlaceholder: '请输入短信里的数字验证码',
    submit: '确认并信任本设备',
    cancel: '取消',
    invalid: '请输入 4–8 位数字验证码',
    failed: '验证未完成，请稍后重试',
    note: '验证码由学校统一身份认证发送：本项目不保存验证码，也不会代你操作学校业务。',
  },
  a11y: {
    panel: '公告与待办面板',
  },
}
