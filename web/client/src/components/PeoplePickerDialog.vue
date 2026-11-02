<!-- 挑几个人的小窗（2026-11-02 网页版「权限管理」），照电脑版 ui/widgets/people_picker_dialog.py：
     「能看到的文件夹」（scopeMode）上面两个选项「全部文件夹」/「只看和这些人相关的」，下面一张可勾的名单；自己那一行恒勾着、灰着
     （自己相关的文件夹恒看得见，账号服务那边也恒带上自己）。选了「全部文件夹」名单灰掉。「指定相关的人」只有名单。
     名单就是服务端照 bll/auth/access_admin.roster 给的人，照它的先后；「搜索」按名字筛（只筛摆着的，不动勾）。
     窗上的字（两个选项、标题）由服务端交；只有名字（铁律 12）。纯界面：交回 (全部没有, 勾着的人的键，不含自己)。 -->
<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { zh } from '../locale/zh-CN'

export interface PickPerson { key: string; label: string }

const props = withDefaults(defineProps<{
  open: boolean
  title: string
  people: PickPerson[]
  picked: string[]
  scopeMode?: boolean
  allOn?: boolean
  fixedKeys?: string[]
  allChoice?: string
  someChoice?: string
}>(), { scopeMode: false, allOn: false, fixedKeys: () => [], allChoice: '', someChoice: '' })
const emit = defineEmits<{ (e: 'done', allOn: boolean, keys: string[]): void; (e: 'close'): void }>()

const checked = ref<Set<string>>(new Set())
const all = ref(false)
const needle = ref('')

watch(() => props.open, (open) => {
  if (!open) return
  checked.value = new Set([...props.picked, ...props.fixedKeys])
  all.value = props.scopeMode && props.allOn
  needle.value = ''
}, { immediate: true })

const shown = computed(() => {
  const n = needle.value.trim().toLowerCase()
  return n ? props.people.filter((p) => p.label.toLowerCase().includes(n)) : props.people
})

function fixed(key: string): boolean {
  return props.fixedKeys.includes(key)
}

function toggle(key: string, on: boolean) {
  if (fixed(key)) return
  const next = new Set(checked.value)
  if (on) next.add(key)
  else next.delete(key)
  checked.value = next
}

function ok() {
  emit('done', props.scopeMode && all.value,
       props.people.map((p) => p.key).filter((k) => checked.value.has(k) && !fixed(k)))
}
</script>

<template>
  <a-modal :open="open" :title="title" :footer="null" centered width="380px" destroy-on-close @cancel="emit('close')">
    <a-radio-group v-if="scopeMode" v-model:value="all" class="mode">
      <a-radio :value="true">{{ allChoice }}</a-radio>
      <a-radio :value="false">{{ someChoice }}</a-radio>
    </a-radio-group>
    <a-input v-model:value="needle" class="search" :placeholder="zh.ph.search" :aria-label="zh.ph.search" allow-clear />
    <ul class="list" :class="{ off: scopeMode && all }" role="listbox" :aria-label="title">
      <li v-for="p in shown" :key="p.key">
        <a-checkbox :checked="checked.has(p.key)" :disabled="fixed(p.key) || (scopeMode && all)"
                    @change="(e: any) => toggle(p.key, e.target.checked)">{{ p.label }}</a-checkbox>
      </li>
    </ul>
    <div class="keys">
      <span class="gap" />
      <a-button type="primary" @click="ok">{{ zh.name.ok }}</a-button>
      <a-button @click="emit('close')">{{ zh.name.cancel }}</a-button>
    </div>
  </a-modal>
</template>

<style scoped>
.mode {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-bottom: 8px;
}

.search {
  margin-bottom: 8px;
}

.list {
  margin: 0;
  padding: 4px 0;
  list-style: none;
  border: 1px solid var(--border-card);
  border-radius: var(--radius-panel);
  overflow: auto;
  min-height: 240px;
  max-height: 50vh;
}

.list.off {
  opacity: 0.6;
}

.list li {
  padding: 4px 10px;
}

.keys {
  margin-top: 12px;
  display: flex;
  gap: 8px;
}

.gap {
  flex: 1;
}
</style>
