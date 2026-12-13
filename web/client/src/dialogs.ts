// 几扇问人的小窗（2026-10-26 网页版第 2 期），整个应用只摆一份（components/GlobalDialogs.vue 挂在 App.vue 里）：
// 问一句（确认 / 取消）、填一格字、从几项里挑一项、新建订单那五格、一串字（2026-12-12「订单号」那一窗：几个号、第一个当订单号）。
// 页面上只调这几个函数、等它回答，不各自摆一份。
// 照电脑版 ui/widgets/confirm_dialog.ConfirmDialog 与 QInputDialog：窗上只有问题、对象名与那几格的名字（铁律 12），
// 危险的动作缺省焦点在「取消」。关掉窗（Esc、点遮罩、点取消）都算没答。字由调用方交进来（服务端照电脑版给的那一句，或 locale 里的名字）。
import { reactive } from 'vue'

export interface ConfirmAsk {
  title: string
  body: string
  ok: string
  danger?: boolean
  /** 取消键的名字（缺省「取消」；电脑版资源页删东西那几扇写「再想想」） */
  cancel?: string
}

export interface TextAsk {
  title: string
  label: string
  value?: string
  ok?: string
  /** 口令那一格（维护模式）：打出来的字不显示；答完就交出去，这里不留 */
  password?: boolean
}

export interface ChoiceAsk {
  title: string
  prompt: string
  options: { key: string; label: string }[]
  /** 缺省选中哪一项 */
  value?: string
  ok?: string
}

export interface FormField {
  key: string
  label: string
  /** 日期格：点月历 */
  date?: boolean
  /** 补全的候选 */
  options?: string[]
  /** 这一格空着「确定」灰着、回车不交（同电脑版新建订单那一扇：客户没填「新建」灰着） */
  required?: boolean
  /** 勾选框（2026-12-08 新建文件夹那一扇的「不公开」）：勾上这一格的值是 "1"，没勾是 "" */
  check?: boolean
}

/** 一串字（2026-12-12「订单号」那一窗，同电脑版 `ui/widgets/order_numbers_dialog.py`）：一行一个，第一行标 `firstTag`、
 *  后面几行标 `restTag`；能加一行、删一行、把一行挪到最上面。交回去的是去掉首尾空白、空着的不要的那一串。 */
export interface ListAsk {
  title: string
  /** 每一行那一格的名字（读屏名） */
  label: string
  values: string[]
  firstTag: string
  restTag: string
  /** 几颗键的名字：加一行 / 删掉这一行 / 挪到最上面 */
  add: string
  drop: string
  first: string
  ok?: string
}

export interface FormAsk {
  title: string
  fields: FormField[]
  values: Record<string, string>
  ok: string
}

type Pending =
  | { kind: 'confirm'; ask: ConfirmAsk; resolve: (yes: boolean) => void }
  | { kind: 'text'; ask: TextAsk; resolve: (v: string | null) => void }
  | { kind: 'choice'; ask: ChoiceAsk; resolve: (v: string | null) => void }
  | { kind: 'form'; ask: FormAsk; resolve: (v: Record<string, string> | null) => void }
  | { kind: 'list'; ask: ListAsk; resolve: (v: string[] | null) => void }

/** 眼前那一扇（一次只摆一扇；前一扇还没答又来一扇时，前一扇算没答） */
export const dialog = reactive<{ current: Pending | null }>({ current: null })

function open(next: Pending): void {
  const before = dialog.current
  dialog.current = next
  if (!before) return
  if (before.kind === 'confirm') before.resolve(false)
  else before.resolve(null)
}

export function askConfirm(ask: ConfirmAsk): Promise<boolean> {
  return new Promise((resolve) => open({ kind: 'confirm', ask, resolve }))
}

export function askText(ask: TextAsk): Promise<string | null> {
  return new Promise((resolve) => open({ kind: 'text', ask, resolve }))
}

export function askChoice(ask: ChoiceAsk): Promise<string | null> {
  return new Promise((resolve) => open({ kind: 'choice', ask, resolve }))
}

export function askForm(ask: FormAsk): Promise<Record<string, string> | null> {
  return new Promise((resolve) => open({ kind: 'form', ask, resolve }))
}

export function askList(ask: ListAsk): Promise<string[] | null> {
  return new Promise((resolve) => open({ kind: 'list', ask, resolve }))
}

/** 答了（`value` 是确认与否 / 填的字 / 挑的那一项 / 那几格 / 那一串；null = 没答） */
export function answer(value: unknown): void {
  const cur = dialog.current
  if (!cur) return
  dialog.current = null
  if (cur.kind === 'confirm') cur.resolve(Boolean(value))
  else if (cur.kind === 'text') cur.resolve(value === null ? null : String(value ?? ''))
  else if (cur.kind === 'choice') cur.resolve(value === null ? null : String(value ?? ''))
  else if (cur.kind === 'list') {
    cur.resolve(value === null ? null : (value as string[]).map((v) => String(v ?? '').trim()).filter((v) => v))
  } else cur.resolve(value === null ? null : (value as Record<string, string>))
}
