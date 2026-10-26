/**
 * 网页版界面上的全部字（2026-10-26 网页版第 0 期）。组件里不许写中文字面量，一律从这里取。
 *
 * 铁律 5（纯文字）、铁律 12（界面上只许名字 / 数据 / 结果）与 2026-10-15（不说 AI 怎么干的活）由 tests/test_web_text.py 扫：
 * - name.*   名字：页、区块、按钮、字段、菜单项（不超过 12 个字、不带句读）；
 * - ph.*     占位：只许是缺掉的那个字段名本身（不超过 8 个字、不带标点）；
 * - data.*   数据里固定的几个词（缺值写「未提供」，铁律 3）；
 * - result.* 一句结果：刚做的那一下成没成、做不成的原因；不教下一步。
 * 页面名、侧栏分组、单据类型这类名册不在这里抄，由服务端从电脑版同一份判据交过来（/api/shell）。
 */
export const zh = {
  name: {
    app: '明言大脑',
    login: '登录',
    logout: '退出',
    signOut: '登出',
    username: '账号',
    password: '密码',
    search: '搜索',
    back: '返回',
    close: '关闭',
    settings: '设置',
    account: '账号与权限',
    appearance: '外观',
    about: '关于',
    theme: '主题',
    fontScale: '字号',
    refreshAccount: '刷新配置',
    avatar: '头像',
    todos: '待办',
    remindDate: '提醒日期',
    remindTime: '提醒时刻',
    addTodo: '记下',
    edit: '修改',
    delete: '删除',
    clearDone: '清掉做完的',
    refresh: '刷新',
    editTodo: '改待办',
    save: '保存',
    cancel: '取消',
    clearRemind: '清掉提醒时间',
    toMeeting: '去会话记录',
    colRemind: '提醒时间',
    colSource: '来源',
    todoReminder: '待办提醒',
    openTodos: '打开待办',
    snooze: '稍后再提醒',
    dismiss: '知道了',
  },
  ph: {
    username: '账号',
    password: '密码',
    search: '搜索',
    todo: '待办',
    remindDate: '提醒日期',
    remindTime: '提醒时刻',
  },
  data: {
    notProvided: '未提供',
    noTodos: '没有待办',
    groupCount: (name: string, n: number) => `${name}（${n}）`,
    moreRows: (n: number) => `还有 ${n} 条`,
  },
  result: {
    unreachable: '连不上网页版服务器。',
    serverError: (status: number) => `服务器返回异常（状态码 ${status}）。`,
    refreshed: '已刷新配置。',
    saved: '已保存。',
    searching: '正在查',
    notFound: (q: string) => `没有找到「${q}」`,
    noTarget: '这条待办没有能去的页面。',
  },
}

export type Locale = typeof zh
