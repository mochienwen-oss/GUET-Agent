// features/auth/errors.ts —— 学校（CAS）登录失败的文案归口
//
// ★ 后端把学校的失败原因原样回传成中文句子，前端只能按词判断「要不要重置表单」：
//   只有挑战本身过期/失效才值得推倒重来；密码错、图形验证码错、动态码错都能原地重试。
//   这条正则被主页弹窗与 /login 页共用，改口径只需改这一处。
export const CHALLENGE_EXPIRED = /过期|失效|expired/i
