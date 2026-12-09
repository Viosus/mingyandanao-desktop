<!-- 侧栏「权限管理」（2026-11-02 网页版），照电脑版 activity/access_activity.py（手册十七章）：
     只给用公司账号登录的本厂管理员（侧栏那一项只对他们摆；别人进来照实说一句）。页头三段「人员」「岗位」「文件夹」+「刷新」。
     - 人员：一个人一行——账号、姓名、等级、岗位、能看到的文件夹，后面六格勾选框（看公司知识库 / 看 AI 规则 / 只看收集完全 / 三项维护权限）。
       「岗位」那一格是下拉（没有岗位 + 各岗位；管理员那一格只摆「全部」），改岗位同改别的格——「保存」只发改过的那几个人、改过的那几格
       （判在服务端 bll/auth/access_admin.changes）。「改能看到的文件夹」「保存」摆在表上面（电脑版在表下面；网页右下角是返回圆钮）。
       「能看到的文件夹」那一格双击（或选中那一行点「改能看到的文件夹」）开挑人小窗。管理员那几行恒全有、恒看全部，勾不了。
       「新建账号」（2026-11-02）开 RegisterAccountDialog 帮新员工 / 外协人员在账号服务里建账号：建成了结果行写账号与初始密码
       （只这一次）、整页重读（手上改了还没存的照留）；没建成小窗不关、原因写在窗底。
     - 岗位（2026-11-02）：左边岗位表（岗位 / 能用的功能 / 人数），右边编辑区——岗位名 + 功能树（一页一个父勾，下面是子功能；父勾 = 整页；
       「设置」那一页恒勾着、灰着）+「保存这个岗位」；上面「新建岗位」「删除岗位」（删先问「删除岗位「X」？」，上面还有人的账号服务拒绝、照它说）。
       目录（哪几页、每页哪几样）由服务端照 bll/auth/features.PAGES 交，存回去时服务端按 compact 收成 * / 页.* / 具体键。
     - 文件夹：订单号 / 客户 / 项目名称 / 相关的人（更改记录里认出来的）/ 指定的人（管理员补的）；筛「认不出和谁相关的」；
       多选几个点「指定相关的人」或双击，整份换掉「指定的人」（一个都不勾 = 清掉）。
     - 右键（三张表一样，同电脑版 install_row_menu）：复制「X」、复制整行、全选、问 AI（只填进明言AI 的输入框）。
     - 岗位编辑区岗位名下面一格「外协人员」（2026-11-05，同电脑版 `_role_outsourcer`），新建 / 保存时一起发。
     - 等级与重置密码（2026-11-26，同电脑版）：「等级」那一格对不是管理员的人是下拉（普通 / 高级，服务端交 memberships），改了同别的格
       「保存」才发；「重置密码」照选中的那一个人，先问服务端交的那一句（问题 + 对象名）、点了才把他的密码重置成统一的初始密码，
       结果行写那一句。管理员那几行灰着。
     - 车间（2026-12-09，同电脑版第四段）：公司库里的车间名单合上本公司账号（外协不摆）——账号 / 姓名 / 岗位 / 排单 / 停用，右边是
       当前那一行的工序（勾哪几道就是他那几道）；管理员恒是排单的人、那一格勾着灰着；名单里还没有的人改了才登记进去。「保存」只发改过的
       那几个人、改过的那几格（POST access/shop，判据在服务端 bll/shop/service.save_crew），结果一人一句写在下面。
     表头、段名、筛子、挑人小窗的两个选项与标题、岗位那一段的字、结果那几句全由服务端照电脑版同一份交；这里只有键的名字（铁律 12）。 -->
<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { api, errorText } from '../api'
import { askAi } from '../chat/chatState'
import ContextMenu from '../components/ContextMenu.vue'
import DetailsTable from '../components/DetailsTable.vue'
import IconButton from '../components/IconButton.vue'
import PeoplePickerDialog from '../components/PeoplePickerDialog.vue'
import RegisterAccountDialog from '../components/RegisterAccountDialog.vue'
import type { RegisterBody, RegisterTexts } from '../components/RegisterAccountDialog.vue'
import StateLine from '../components/StateLine.vue'
import { cellTextAt, copyCell, copyCellEntry, copyLabels, copyText } from '../composables/copy'
import { askConfirm } from '../dialogs'
import { useSelection } from '../composables/selection'
import { zh } from '../locale/zh-CN'
import { can, session } from '../session'
import type { AccessMember, AccessRole, AccessState, CrewRow, MenuEntry } from '../types'
import { isBuilt } from './registry'

/** 一个人在页上的样子：那六格、「能看到的文件夹」、岗位（null = 没岗位）与等级的码（2026-11-26） */
interface Edit { switches: Record<string, boolean>; scope: string[] | null; role: number | null; membership: string }
/** 岗位表的一行多交一格：这个岗位是不是外协人员（2026-11-05，同电脑版编辑区那一格） */
type Role = AccessRole & { outsourcer?: boolean }

const state = ref<AccessState | null>(null)
const segment = ref('people')
const error = ref('')
const busy = ref(false)
const peopleSaid = ref('')
const folderSaid = ref('')
const roleSaid = ref('')
const shopSaid = ref('')
const edits = ref<Record<string, Edit>>({})
const loaded = ref<Record<string, Edit>>({})
const currentUser = ref('')
const filter = ref('all')

const title = computed(() => session.shell?.admin?.find((i) => i.key === 'access')?.label ?? '')
const members = computed(() => state.value?.members ?? [])
const people = computed(() => state.value?.people ?? [])
const texts = computed(() => state.value?.texts ?? {})
const switchKeys = computed(() => state.value?.switch_keys ?? [])
// 表头：账号、姓名、等级、岗位、能看到的文件夹，再是那六格（member_columns 同一份先后）
const switchLabels = computed(() => (state.value?.member_columns ?? []).slice(5))
/** 「没有岗位」在下拉里用空串占位（a-select 不认 null） */
const NO_ROLE = ''
const roleOptions = computed(() => (state.value?.role_choices ?? []).map((c) => ({ value: c.id === null ? NO_ROLE : String(c.id), label: c.label })))

function copyEdit(m: AccessMember): Edit {
  return { switches: { ...m.switches }, scope: m.scope === null ? null : [...m.scope], role: m.role,
    membership: m.membership ?? '' }
}

/** 「等级」下拉的两个选项（服务端照 access_admin.MEMBERSHIP_CHOICES 交） */
const membershipOptions = computed(() => (state.value?.memberships ?? []).map((o) => ({ value: o.key, label: o.label })))

function apply(s: AccessState) {
  state.value = s
  error.value = ''
  edits.value = Object.fromEntries((s.members ?? []).map((m) => [m.username, copyEdit(m)]))
  loaded.value = Object.fromEntries((s.members ?? []).map((m) => [m.username, copyEdit(m)]))
  peopleSaid.value = s.people_note
  folderSaid.value = s.folder_note
  roleSaid.value = s.role_note
  applyCrew(s)
  if (!(s.members ?? []).some((m) => m.username === currentUser.value)) currentUser.value = ''
  folderSel.keep()
  peopleSel.keep()
  roleSel.keep()
  syncRoleEditor()
}

async function call(path: string, body?: unknown, method = 'POST') {
  busy.value = true
  try {
    apply(await api<AccessState>(path, body === undefined && method === 'POST' ? {} : { method, body }))
  } catch (err) {
    if (!state.value) error.value = errorText(err)
    else if (segment.value === 'folders') folderSaid.value = errorText(err)
    else if (segment.value === 'roles') roleSaid.value = errorText(err)
    else if (segment.value === 'shop') shopSaid.value = errorText(err)
    else peopleSaid.value = errorText(err)
  } finally {
    busy.value = false
  }
}

function refresh() {
  void call('access')
}

// ---------------------------------------------------------------- 人员

function sameEdit(a: Edit | undefined, b: Edit | undefined): boolean {
  if (!a || !b) return true
  if (Object.keys(a.switches).some((k) => !!a.switches[k] !== !!b.switches[k])) return false
  if ((a.scope === null) !== (b.scope === null)) return false
  if (a.role !== b.role) return false
  if (a.membership !== b.membership) return false
  return JSON.stringify(a.scope ?? []) === JSON.stringify(b.scope ?? [])
}

const dirtyCount = computed(() => members.value.filter((m) => !m.fixed && !sameEdit(loaded.value[m.username], edits.value[m.username])).length)

function toggle(m: AccessMember, key: string, on: boolean) {
  if (m.fixed) return
  const e = edits.value[m.username]
  if (!e) return
  edits.value = { ...edits.value, [m.username]: { ...e, switches: { ...e.switches, [key]: on } } }
}

function setRole(m: AccessMember, value: string) {
  if (m.fixed) return
  const e = edits.value[m.username]
  if (!e) return
  edits.value = { ...edits.value, [m.username]: { ...e, role: value === NO_ROLE ? null : Number(value) } }
}

function setMembership(m: AccessMember, value: string) {
  if (m.fixed || !m.editable_membership) return
  const e = edits.value[m.username]
  if (!e) return
  edits.value = { ...edits.value, [m.username]: { ...e, membership: value } }
}

/** 「等级」那一格此刻的字：改过了照下拉那一项的名字，没改照服务端那一格 */
function membershipText(m: AccessMember): string {
  const code = edits.value[m.username]?.membership ?? m.membership ?? ''
  return membershipOptions.value.find((o) => o.value === code)?.label ?? m.membership_label
}

function roleValue(m: AccessMember): string {
  const r = edits.value[m.username]?.role ?? null
  return r === null ? NO_ROLE : String(r)
}

/** 「能看到的文件夹」那一格：没改过照服务端那一句；改过照服务端交的几种样子现拼（同 access_admin.scope_text） */
function scopeText(m: AccessMember): string {
  const e = edits.value[m.username]
  const was = loaded.value[m.username]
  if (m.fixed || !e) return m.scope_text
  if (sameEdit(e, was)) return m.scope_text
  if (e.scope === null) return texts.value.scope_all ?? ''
  const byKey = new Map(people.value.map((p) => [p.key, p.label]))
  const names: string[] = []
  for (const k of e.scope) {
    if (k === m.key) continue
    const name = byKey.get(k) ?? k.slice(2)
    if (!names.includes(name)) names.push(name)
  }
  return names.length ? (texts.value.scope_some ?? '').replace('{names}', names.join('、')) : (texts.value.scope_self ?? '')
}

const selectedMember = computed(() => members.value.find((m) => m.username === currentUser.value) ?? null)
/** 人员表的选中（同电脑版：那张表装了右键菜单之后能多选；「改能看到的文件夹」照最后点的那一个人 `currentUser`） */
const peopleSel = useSelection<string>(() => members.value.map((m) => m.username))

function pickMember(m: AccessMember, ev: MouseEvent) {
  peopleSel.click(m.username, ev)
  currentUser.value = m.username
}

function memberOn(m: AccessMember): boolean {
  return peopleSel.selected.value.length ? peopleSel.isSelected(m.username) : m.username === currentUser.value
}

const picker = ref<{ open: boolean; mode: 'scope' | 'assign'; title: string; picked: string[]; allOn: boolean; fixed: string[] }>(
  { open: false, mode: 'scope', title: '', picked: [], allOn: false, fixed: [] })

function editScope(m: AccessMember | null = selectedMember.value) {
  if (!m) return
  currentUser.value = m.username
  if (m.fixed) {
    peopleSaid.value = texts.value.admin_all ?? ''
    return
  }
  const e = edits.value[m.username]
  picker.value = {
    open: true, mode: 'scope', title: (texts.value.scope_title ?? '').replace('{name}', m.name || m.username),
    picked: e?.scope ?? [], allOn: e?.scope === null, fixed: [m.key],
  }
}

// ---------------------------------------------------------------- 新建账号（2026-11-02，电脑版 access_activity.new_account）

/** 服务端交的那一份里多出来的一格：「新建账号」小窗上的字 */
interface RegisterReply { ok: boolean; said: string; password: string; state: AccessState | null }
const registerTexts = computed(() => (state.value as (AccessState & { register?: RegisterTexts }) | null)?.register ?? null)
const reg = ref({ open: false, busy: false, said: '' })

function openRegister() {
  reg.value = { open: true, busy: false, said: '' }
}

/** 建成了：整页换成重读的那一份，但页上改了还没存的那几个人、岗位编辑区里没存的照留（同电脑版 keep_pending） */
function applyKeeping(s: AccessState) {
  const held = members.value.filter((m) => !m.fixed && !sameEdit(loaded.value[m.username], edits.value[m.username]))
    .map((m) => [m.username, edits.value[m.username], loaded.value[m.username]] as const)
  const roleDraft = { creating: creating.value, id: currentRole.value, name: roleName.value, checked: new Set(checked.value),
    outsourcer: roleOutsourcer.value }
  apply(s)
  const now = new Set((s.members ?? []).map((m) => m.username))
  for (const [u, edit, was] of held) {
    if (!now.has(u) || !edit || !was) continue
    edits.value = { ...edits.value, [u]: edit }
    loaded.value = { ...loaded.value, [u]: was }
  }
  if (roleDraft.creating || (roleDraft.id !== null && roles.value.some((r) => r.id === roleDraft.id))) {
    creating.value = roleDraft.creating
    currentRole.value = roleDraft.id
    roleName.value = roleDraft.name
    checked.value = roleDraft.checked
    roleOutsourcer.value = roleDraft.outsourcer
  }
}

async function submitRegister(body: RegisterBody) {
  reg.value = { ...reg.value, busy: true, said: registerTexts.value?.busy ?? '' }
  try {
    const got = await api<RegisterReply>('access/register', { method: 'POST', body })
    if (got.ok && got.state) {
      applyKeeping(got.state)
      peopleSaid.value = got.said
      reg.value = { open: false, busy: false, said: '' }
    } else {
      reg.value = { ...reg.value, busy: false, said: got.said }
    }
  } catch (err) {
    reg.value = { ...reg.value, busy: false, said: errorText(err) }
  }
}

async function save() {
  if (!dirtyCount.value) {
    peopleSaid.value = texts.value.no_change ?? ''
    return
  }
  const pack = (src: Record<string, Edit>) => members.value.filter((m) => !m.fixed).map((m) => ({
    username: m.username, switches: src[m.username]?.switches ?? {}, scope: src[m.username]?.scope ?? null,
    role: src[m.username]?.role ?? null, membership: src[m.username]?.membership ?? '' }))
  await call('access/save', { before: pack(loaded.value), after: pack(edits.value) })
}

// ---------------------------------------------------------------- 重置密码（2026-11-26，电脑版 access_activity.reset_password）

/** 不带 confirm 交回那一问；带了交回结果那一句 */
interface ResetReply { ask?: string; confirm?: string; ok?: boolean; said?: string }

async function resetPassword(m: AccessMember | null = selectedMember.value) {
  if (!m) {
    peopleSaid.value = texts.value.no_person ?? ''
    return
  }
  busy.value = true
  try {
    const first = await api<ResetReply>('access/reset-password', { method: 'POST', body: { username: m.username } })
    if (!first.ask) return
    busy.value = false
    const yes = await askConfirm({ title: texts.value.reset ?? '', body: first.ask, ok: first.confirm ?? texts.value.reset ?? '',
      danger: true })
    if (!yes) return
    busy.value = true
    peopleSaid.value = texts.value.resetting ?? ''
    const got = await api<ResetReply>('access/reset-password', { method: 'POST', body: { username: m.username, confirm: true } })
    peopleSaid.value = got.said ?? ''
  } catch (err) {
    peopleSaid.value = errorText(err)
  } finally {
    busy.value = false
  }
}

// ---------------------------------------------------------------- 岗位（2026-11-02）

const roles = computed<Role[]>(() => (state.value?.roles ?? []) as Role[])
const catalog = computed(() => state.value?.catalog ?? [])
const always = computed(() => new Set(state.value?.always ?? []))
const roleRows = computed(() => roles.value.map((r) => ({ id: r.id, values: [r.name, r.text, String(r.count)] })))
/** 选中的岗位 id；null = 正在新建（编辑区是空的那一份） */
const currentRole = ref<number | null>(null)
const creating = ref(false)
const roleName = ref('')
const checked = ref<Set<string>>(new Set())
/** 「外协人员」那一格（2026-11-05，同电脑版 `_role_outsourcer`）：这个岗位上的人只看发给自己的文件 */
const roleOutsourcer = ref(false)
/** 岗位表的选中（右键「复制整行」「全选」「问 AI」用；编辑区照最后点的那一个摆，同电脑版 currentRow） */
const roleSel = useSelection<number>(() => roles.value.map((r) => r.id))
const roleNameMax = computed(() => Number(texts.value.role_name_max) || 32)

function allKeys(): string[] {
  const out: string[] = []
  for (const p of catalog.value) {
    out.push(p.key)
    for (const s of p.subs) out.push(s.key)
  }
  return out
}

/** 编辑区照选中的那一个岗位摆（新建时空名、全部勾着）；「设置」那一页恒勾着 */
function syncRoleEditor() {
  if (creating.value) {
    checked.value = new Set([...checked.value, ...always.value])
    return
  }
  const r = roles.value.find((x) => x.id === currentRole.value) ?? null
  if (!r) {
    currentRole.value = null
    roleName.value = ''
    checked.value = new Set()
    roleOutsourcer.value = false
    return
  }
  roleName.value = r.name
  checked.value = new Set([...r.granted, ...always.value])
  roleOutsourcer.value = !!r.outsourcer
}

function pickRole(id: number) {
  creating.value = false
  currentRole.value = id
  syncRoleEditor()
}

function onRolePick(id: number, ev: MouseEvent) {
  roleSel.click(id, ev)
  pickRole(id)
}

function newRole() {
  creating.value = true
  currentRole.value = null
  roleSel.clear()
  roleName.value = ''
  roleOutsourcer.value = false
  checked.value = new Set([...allKeys(), ...always.value])
}

function isOn(key: string): boolean {
  return checked.value.has(key)
}

function setPage(page: { key: string; subs: { key: string }[] }, on: boolean) {
  if (always.value.has(page.key) && !on) return
  const next = new Set(checked.value)
  if (on) {
    next.add(page.key)
    for (const s of page.subs) next.add(s.key)
  } else {
    next.delete(page.key)
    for (const s of page.subs) next.delete(s.key)
  }
  checked.value = next
}

function setSub(page: { key: string }, key: string, on: boolean) {
  const next = new Set(checked.value)
  if (on) {
    next.add(key)
    next.add(page.key)      // 子功能要先有它那一页
  } else next.delete(key)
  checked.value = next
}

const editingRole = computed(() => creating.value || currentRole.value !== null)
const roleTitle = computed(() => (texts.value.role_features_title ?? '').replace('{name}', roleName.value.trim()))

async function saveRole() {
  const body = { name: roleName.value.trim(), keys: [...checked.value], outsourcer: roleOutsourcer.value }
  if (creating.value) {
    const wanted = body.name
    await call('access/roles', body)
    const made = roles.value.find((r) => r.name === wanted)
    if (made) {
      creating.value = false
      currentRole.value = made.id
      roleSel.ensure(made.id)
      syncRoleEditor()
    }
    return
  }
  if (currentRole.value === null) {
    roleSaid.value = texts.value.role_none_selected ?? ''
    return
  }
  await call(`access/roles/${currentRole.value}`, body, 'PUT')
}

async function deleteRole() {
  const r = roles.value.find((x) => x.id === currentRole.value) ?? null
  if (!r) {
    roleSaid.value = texts.value.role_none_selected ?? ''
    return
  }
  const yes = await askConfirm({ title: texts.value.role_delete ?? '', body: zh.data.deleteRoleAsk(r.name),
    ok: zh.name.delete, danger: true })
  if (!yes) return
  await call(`access/roles/${r.id}`, undefined, 'DELETE')
}

// ---------------------------------------------------------------- 文件夹

const folders = computed(() => {
  const rows = state.value?.folders ?? []
  return filter.value === 'unknown' ? rows.filter((r) => r.unknown) : rows
})
const folderSel = useSelection<number>(() => folders.value.map((r) => r.id))
const folderRows = computed(() => folders.value.map((r) => ({
  id: r.id, values: [r.order_no, r.customer, r.project_name, r.auto_text, r.manual_text] })))

function assignPeople() {
  const picked = folders.value.filter((r) => folderSel.selected.value.includes(r.id))
  if (!picked.length) return
  let common = new Set(picked[0].manual)
  for (const r of picked.slice(1)) common = new Set([...common].filter((k) => r.manual.includes(k)))
  picker.value = { open: true, mode: 'assign', title: texts.value.assign_title ?? '', picked: [...common], allOn: false, fixed: [] }
}

function onPicked(allOn: boolean, keys: string[]) {
  const p = picker.value
  picker.value = { ...p, open: false }
  if (p.mode === 'scope') {
    const m = selectedMember.value
    if (!m) return
    const e = edits.value[m.username]
    edits.value = { ...edits.value, [m.username]: { ...e, scope: allOn ? null : keys } }
    return
  }
  void call('access/assign', { ids: [...folderSel.selected.value], people: keys })
}

// ---------------------------------------------------------------- 车间（2026-12-09）

/** 名单的每一行此刻在页上的样子、读进来那一刻的样子（比出改过的那几格） */
const crewEdits = ref<Record<string, CrewRow>>({})
const crewBase = ref<Record<string, CrewRow>>({})
const crewCurrent = ref('')
const crewRows = computed<CrewRow[]>(() => state.value?.shop?.rows ?? [])
const crewSteps = computed<string[]>(() => state.value?.shop?.steps ?? [])
const crewSel = useSelection<string>(() => crewRows.value.map((r) => r.username))

function copyCrew(r: CrewRow): CrewRow {
  return { ...r, steps: [...r.steps] }
}

function applyCrew(s: AccessState) {
  const rows = s.shop?.rows ?? []
  crewEdits.value = Object.fromEntries(rows.map((r) => [r.username, copyCrew(r)]))
  crewBase.value = Object.fromEntries(rows.map((r) => [r.username, copyCrew(r)]))
  shopSaid.value = s.shop_note ?? ''
  if (!rows.some((r) => r.username === crewCurrent.value)) crewCurrent.value = rows[0]?.username ?? ''
  crewSel.keep()
}

function crewOn(r: CrewRow): boolean {
  return crewSel.selected.value.length ? crewSel.isSelected(r.username) : r.username === crewCurrent.value
}

function pickCrew(r: CrewRow, ev: MouseEvent) {
  crewSel.click(r.username, ev)
  crewCurrent.value = r.username
}

function setCrew(r: CrewRow, patch: Partial<CrewRow>) {
  const e = crewEdits.value[r.username]
  if (!e) return
  crewEdits.value = { ...crewEdits.value, [r.username]: { ...e, ...patch } }
}

function setPlanner(r: CrewRow, on: boolean) {
  if (!r.admin) setCrew(r, { role: on ? 'planner' : 'worker' })
}

function setStep(step: string, on: boolean) {
  const e = crewEdits.value[crewCurrent.value]
  if (!e) return
  const now = new Set(e.steps)
  if (on) now.add(step)
  else now.delete(step)
  // 照能挑的工序的先后存（同电脑版那张清单）
  const known = crewSteps.value.filter((x) => now.has(x))
  const extra = e.steps.filter((x) => !crewSteps.value.includes(x) && now.has(x))
  setCrew(e, { steps: [...known, ...extra] })
}

const crewStepsOf = computed<string[]>(() => crewEdits.value[crewCurrent.value]?.steps ?? [])

/** 改过的人：每项只带改过的那几格（没改的 null）；名单里还没有的人改了才交，交的时候带上名字（同电脑版 ShopCrewEditor.changes） */
function crewChanges(): { username: string; name: string | null; role: string | null; steps: string[] | null; active: boolean | null }[] {
  const out = []
  for (const r of crewRows.value) {
    const e = crewEdits.value[r.username]
    const b = crewBase.value[r.username]
    if (!e || !b) continue
    const got = { username: r.username, name: null as string | null, role: null as string | null,
      steps: null as string[] | null, active: null as boolean | null }
    if (!r.admin && e.role !== b.role) got.role = e.role
    if (JSON.stringify(e.steps) !== JSON.stringify(b.steps)) got.steps = [...e.steps]
    if (e.active !== b.active) got.active = e.active
    if (got.role === null && got.steps === null && got.active === null) continue
    if (!b.listed) got.name = e.name
    out.push(got)
  }
  return out
}

function saveCrew() {
  const changes = crewChanges()
  if (!changes.length) {
    shopSaid.value = state.value?.shop_texts?.same ?? ''
    return
  }
  void call('access/shop', { changes })
}

// ---------------------------------------------------------------- 右键（同电脑版三张表的 install_row_menu）
// 三张表都是：复制「X」、复制整行、全选、问 AI（只填进明言AI 的输入框）。右键点在没选中的那一行上先选它；点在空白处选中照旧

const menu = ref({ open: false, x: 0, y: 0, items: [] as MenuEntry[], on: (_k: string) => {} })

function askable(): boolean {
  return isBuilt('chat') && can('chat')
}

/** 那一页的结果行写那一句（人员 / 岗位 / 文件夹各一行） */
function tell(text: string) {
  if (segment.value === 'folders') folderSaid.value = text
  else if (segment.value === 'roles') roleSaid.value = text
  else if (segment.value === 'shop') shopSaid.value = text
  else peopleSaid.value = text
}

function showMenu(ev: MouseEvent, o: { picked: number; total: number; rowsText: () => string; selectAll: () => void;
  ask: () => void }) {
  const cell = cellTextAt(ev)
  const [copyLabel, copyWhat] = copyLabels(o.picked, false)
  const items: MenuEntry[] = [
    copyCellEntry(cell),
    { key: 'copy', label: copyLabel, disabled: !o.picked },
    { key: 'sep1', label: '', divider: true },
    { key: 'all', label: zh.name.selectAll, disabled: !o.total },
  ]
  if (askable()) items.push({ key: 'sep2', label: '', divider: true }, { key: 'ask', label: zh.name.askAi, disabled: !o.picked })
  menu.value = { open: true, x: ev.clientX, y: ev.clientY, items, on: (key: string) => {
    menu.value.open = false
    if (key === 'copycell') void copyCell(cell).then(tell)
    else if (key === 'copy') void copyText(o.rowsText(), copyWhat).then(tell)
    else if (key === 'all') o.selectAll()
    else if (key === 'ask') o.ask()
  } }
}

/** 人员那一行「复制整行」复制什么：同电脑版那张表的每一格（账号、姓名、等级、岗位、能看到的文件夹；那六格是勾选框，空着） */
function memberRowText(m: AccessMember): string {
  return [m.username, m.name, membershipText(m), m.role_text, scopeText(m), ...switchKeys.value.map(() => '')].join('\t')
}

function memberMenu(ev: MouseEvent, m: AccessMember) {
  peopleSel.ensure(m.username)
  currentUser.value = m.username
  const picked = () => members.value.filter((x) => peopleSel.isSelected(x.username))
  showMenu(ev, {
    picked: picked().length, total: members.value.length,
    rowsText: () => picked().map(memberRowText).join('\n'),
    selectAll: () => peopleSel.selectAll(),
    ask: () => void askAi({ kind: 'accounts', rows: picked().map((x) => ({ name: x.name })) }),
  })
}

function rowsOf(rows: { id: number; values: string[] }[], ids: number[]): string {
  const by = new Map(rows.map((r) => [r.id, r.values.join('\t')]))
  return ids.map((id) => by.get(id) ?? '').filter((s) => s !== '').join('\n')
}

function roleMenu(ev: MouseEvent, id: number | null) {
  if (id !== null && !roleSel.isSelected(id)) {
    roleSel.ensure(id)
    pickRole(id)            // 右键点在没选中的那一行上 = 先选它（编辑区跟着换，同电脑版 itemSelectionChanged）
  }
  const ids = [...roleSel.selected.value]
  showMenu(ev, {
    picked: ids.length, total: roleRows.value.length,
    rowsText: () => rowsOf(roleRows.value, ids),
    selectAll: () => roleSel.selectAll(),
    ask: () => void askAi({ kind: 'table', table: 'roles',
      rows: roles.value.filter((r) => ids.includes(r.id)).map((r) => ({ name: r.name })) }),
  })
}

function folderMenu(ev: MouseEvent, id: number | null) {
  if (id !== null) folderSel.ensure(id)
  const ids = [...folderSel.selected.value]
  showMenu(ev, {
    picked: ids.length, total: folderRows.value.length,
    rowsText: () => rowsOf(folderRows.value, ids),
    selectAll: () => folderSel.selectAll(),
    ask: () => void askAi({ kind: 'folders', ids }),
  })
}

function crewRowText(r: CrewRow): string {
  return [r.username, r.name, r.post, '', ''].join('\t')
}

function crewMenu(ev: MouseEvent, r: CrewRow) {
  crewSel.ensure(r.username)
  crewCurrent.value = r.username
  const picked = () => crewRows.value.filter((x) => crewSel.isSelected(x.username))
  showMenu(ev, {
    picked: picked().length, total: crewRows.value.length,
    rowsText: () => picked().map(crewRowText).join('\n'),
    selectAll: () => crewSel.selectAll(),
    ask: () => void askAi({ kind: 'accounts', rows: picked().map((x) => ({ name: x.name || x.username })) }),
  })
}

// ---------------------------------------------------------------- 离开前问一句

function beforeUnload(ev: BeforeUnloadEvent) {
  if (dirtyCount.value || crewChanges().length) {
    ev.preventDefault()
    ev.returnValue = ''
  }
}

onMounted(() => {
  window.addEventListener('beforeunload', beforeUnload)
  refresh()
})
onBeforeUnmount(() => window.removeEventListener('beforeunload', beforeUnload))
</script>

<template>
  <div class="page-root access">
    <header class="head">
      <h1 class="page-title">{{ title }}</h1>
      <div v-if="state" class="segments" role="tablist">
        <button v-for="s in state.segments" :key="s.key" type="button" role="tab" class="segment"
                :class="{ on: s.key === segment }" :aria-selected="s.key === segment" @click="segment = s.key">{{ s.label }}</button>
      </div>
      <span class="gap" />
      <IconButton icon="refresh" :name="zh.name.refresh" :disabled="busy" @click="refresh" />
    </header>

    <StateLine :text="error" tone="error" />

    <template v-if="state && segment === 'people'">
      <!-- 两颗键摆在表上面：右下角是返回圆钮（电脑版摆在表下面） -->
      <div class="keys">
        <a-button :disabled="!selectedMember || selectedMember.fixed" @click="editScope()">{{ zh.name.changeScope }}</a-button>
        <a-button :disabled="busy || reg.busy || state.members === null || !registerTexts" @click="openRegister">{{ zh.name.newAccount }}</a-button>
        <a-button v-if="texts.reset" :disabled="busy || !selectedMember || selectedMember.fixed" @click="resetPassword()">{{ texts.reset }}</a-button>
        <span class="gap" />
        <a-button type="primary" :disabled="busy || !members.length" @click="save">{{ zh.name.save }}</a-button>
      </div>
      <div class="table-wrap">
        <table class="people">
          <thead>
            <tr><th v-for="c in state.member_columns" :key="c">{{ c }}</th></tr>
          </thead>
          <tbody>
            <tr v-for="m in members" :key="m.username" class="row" :class="{ on: memberOn(m) }"
                @click="pickMember(m, $event)" @contextmenu.prevent="memberMenu($event, m)">
              <td data-kind="data">{{ m.username }}</td>
              <td data-kind="data">{{ m.name }}</td>
              <td class="role-cell">
                <a-select v-if="m.editable_membership && membershipOptions.length" class="role-select" size="small"
                          :value="edits[m.username]?.membership ?? m.membership" :options="membershipOptions"
                          :aria-label="state.member_columns[2]" @change="(v: string) => setMembership(m, String(v ?? ''))" />
                <span v-else data-kind="data">{{ membershipText(m) }}</span>
              </td>
              <td class="role-cell">
                <span v-if="m.fixed" data-kind="data">{{ m.role_text }}</span>
                <a-select v-else class="role-select" size="small" :value="roleValue(m)" :options="roleOptions"
                          :aria-label="state.member_columns[3]" @change="(v: string) => setRole(m, String(v ?? ''))" />
              </td>
              <td data-kind="data" class="scope" @dblclick="editScope(m)">{{ scopeText(m) }}</td>
              <td v-for="(key, i) in switchKeys" :key="key" class="switch">
                <a-checkbox :checked="!!edits[m.username]?.switches[key]" :disabled="m.fixed"
                            :aria-label="switchLabels[i]"
                            @change="(e: any) => toggle(m, key, e.target.checked)" />
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="result-line" role="status" data-kind="data">{{ peopleSaid }}</div>
    </template>

    <template v-else-if="state && segment === 'roles'">
      <div class="keys">
        <a-button @click="newRole">{{ texts.role_new }}</a-button>
        <a-button danger :disabled="busy || currentRole === null" @click="deleteRole">{{ texts.role_delete }}</a-button>
        <span class="gap" />
      </div>
      <div class="roles-body">
        <DetailsTable class="roles-table" :columns="state.role_columns" :rows="roleRows"
                      :selected="roleSel.selected.value.length ? roleSel.selected.value : (currentRole !== null ? [currentRole] : [])"
                      @pick="onRolePick" @open="(id: number) => pickRole(id)" @clear="() => {}" @menu="roleMenu" />
        <section v-if="editingRole" class="role-editor panel">
          <label class="field-label" for="role-name">{{ texts.role_name }}</label>
          <a-input id="role-name" v-model:value="roleName" :maxlength="roleNameMax" :aria-label="texts.role_name" />
          <a-checkbox v-model:checked="roleOutsourcer">{{ texts.role_outsourcer }}</a-checkbox>
          <div class="tree-title" data-kind="data">{{ roleTitle }}</div>
          <div class="tree">
            <div v-for="p in catalog" :key="p.key" class="tree-page">
              <a-checkbox :checked="isOn(p.key)" :disabled="always.has(p.key)" class="page-check"
                          @change="(e: any) => setPage(p, e.target.checked)">{{ p.label }}</a-checkbox>
              <div v-if="p.subs.length" class="tree-subs">
                <a-checkbox v-for="s in p.subs" :key="s.key" :checked="isOn(s.key)"
                            @change="(e: any) => setSub(p, s.key, e.target.checked)">{{ s.label }}</a-checkbox>
              </div>
            </div>
          </div>
          <div class="keys">
            <span class="gap" />
            <a-button type="primary" :disabled="busy" @click="saveRole">{{ texts.role_save }}</a-button>
          </div>
        </section>
      </div>
      <div class="result-line" role="status" data-kind="data">{{ roleSaid }}</div>
    </template>

    <template v-else-if="state && segment === 'folders'">
      <div class="keys">
        <a-select v-model:value="filter" class="filter" :aria-label="zh.name.filter"
                  :options="state.filters.map((f) => ({ value: f.key, label: f.label }))" />
        <span class="gap" />
        <a-button :disabled="busy || !folderSel.selected.value.length" @click="assignPeople">{{ zh.name.assignPeople }}</a-button>
      </div>
      <DetailsTable class="folders" :columns="state.folder_columns" :rows="folderRows" :selected="folderSel.selected.value"
                    @pick="(id: number, ev: MouseEvent) => folderSel.click(id, ev)" @open="(id: number) => { folderSel.ensure(id); assignPeople() }"
                    @menu="folderMenu" @clear="folderSel.clear()" />
      <div class="result-line" role="status" data-kind="data">{{ folderSaid }}</div>
    </template>

    <template v-else-if="state && segment === 'shop'">
      <div class="keys">
        <span class="gap" />
        <a-button type="primary" :disabled="busy || !state.shop" @click="saveCrew">{{ state.shop_texts?.save }}</a-button>
      </div>
      <div class="shop-body">
        <div class="table-wrap">
          <table class="people">
            <thead>
              <tr><th v-for="c in state.shop_columns ?? []" :key="c">{{ c }}</th></tr>
            </thead>
            <tbody>
              <tr v-for="r in crewRows" :key="r.username" class="row" :class="{ on: crewOn(r) }"
                  @click="pickCrew(r, $event)" @contextmenu.prevent="crewMenu($event, r)">
                <td data-kind="data">{{ r.username }}</td>
                <td data-kind="data">{{ r.name }}</td>
                <td data-kind="data">{{ r.post }}</td>
                <td class="switch">
                  <a-checkbox :checked="r.admin || crewEdits[r.username]?.role === 'planner'" :disabled="r.admin"
                              :aria-label="(state.shop_columns ?? [])[3]"
                              @change="(e: any) => setPlanner(r, e.target.checked)" />
                </td>
                <td class="switch">
                  <a-checkbox :checked="crewEdits[r.username]?.active === false"
                              :aria-label="(state.shop_columns ?? [])[4]"
                              @change="(e: any) => setCrew(r, { active: !e.target.checked })" />
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <section v-if="crewCurrent" class="crew-steps panel">
          <div class="tree-title">{{ state.shop_texts?.steps }}</div>
          <a-checkbox v-for="s in crewSteps" :key="s" :checked="crewStepsOf.includes(s)"
                      @change="(e: any) => setStep(s, e.target.checked)">{{ s }}</a-checkbox>
        </section>
      </div>
      <div class="result-line" role="status" data-kind="data">{{ shopSaid }}</div>
    </template>

    <PeoplePickerDialog :open="picker.open" :title="picker.title" :people="people" :picked="picker.picked"
                        :scope-mode="picker.mode === 'scope'" :all-on="picker.allOn" :fixed-keys="picker.fixed"
                        :all-choice="texts.all_choice" :some-choice="texts.some_choice"
                        @done="onPicked" @close="picker = { ...picker, open: false }" />
    <RegisterAccountDialog :open="reg.open" :texts="registerTexts" :roles="state?.role_choices ?? []" :busy="reg.busy"
                           :said="reg.said" @submit="submitRegister" @close="reg = { ...reg, open: false }" />
    <ContextMenu :open="menu.open" :x="menu.x" :y="menu.y" :items="menu.items"
                 @pick="menu.on" @close="menu.open = false" />
  </div>
</template>

<style scoped>
.access {
  height: 100%;
  box-sizing: border-box;
  padding: 20px 24px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.head {
  display: flex;
  align-items: center;
  gap: 20px;
}

.page-title {
  margin: 0;
  font-size: 1.375rem;
  font-weight: 600;
}

.segments {
  display: flex;
  gap: 4px;
  padding: 3px;
  border-radius: var(--radius-button);
  background: var(--bg-strip);
}

.segment {
  border: 0;
  background: transparent;
  font: inherit;
  color: var(--text-secondary);
  padding: 4px 14px;
  border-radius: var(--radius-button);
  cursor: pointer;
}

.segment.on {
  background: var(--bg-card);
  color: var(--accent-primary);
  font-weight: 600;
}

.gap {
  flex: 1;
}

.table-wrap {
  flex: 1;
  min-height: 0;
  overflow: auto;
}

table {
  width: 100%;
  border-collapse: collapse;
}

th {
  position: sticky;
  top: 0;
  background: var(--table-header);
  color: var(--text-secondary);
  font-weight: 600;
  text-align: left;
  padding: 6px 12px;
  border-bottom: 1px solid var(--border-subtle);
  white-space: nowrap;
  z-index: 1;
}

td {
  padding: 4px 12px;
  height: 30px;
  border-bottom: 1px solid var(--border-subtle);
  white-space: nowrap;
}

.row:hover {
  background: var(--bg-hover);
}

.row.on {
  background: var(--table-sel);
}

.scope {
  cursor: pointer;
  white-space: normal;
  min-width: 140px;
}

.role-cell {
  min-width: 130px;
}

.role-select {
  width: 120px;
}

.switch {
  text-align: center;
}

.keys {
  display: flex;
  align-items: center;
  gap: 8px;
}

.filter {
  min-width: 180px;
}

.folders {
  flex: 1;
  min-height: 0;
}

/* 岗位那一段：左表右编辑区 */
.roles-body {
  flex: 1;
  min-height: 0;
  display: flex;
  gap: 16px;
}

.roles-table {
  flex: 1;
  min-width: 0;
  min-height: 0;
}

.role-editor {
  width: 420px;
  flex: none;
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  overflow: auto;
}

/* 车间那一段：左表右工序（2026-12-09） */
.shop-body {
  flex: 1;
  min-height: 0;
  display: flex;
  gap: 16px;
}

.crew-steps {
  width: 260px;
  flex: none;
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  overflow: auto;
}

.field-label {
  color: var(--text-secondary);
}

.tree-title {
  font-weight: 600;
  margin-top: 6px;
}

.tree {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.tree-page {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.page-check {
  font-weight: 600;
}

.tree-subs {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 14px;
  padding-left: 24px;
}
</style>
