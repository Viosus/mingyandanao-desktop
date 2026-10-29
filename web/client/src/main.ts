// 网页版前端入口（2026-10-26 网页版第 0 期）。Ant Design Vue 只按用到的组件注册（包小一点）。
import { createApp } from 'vue'
import {
  AutoComplete, Button, Checkbox, ConfigProvider, DatePicker, Drawer, Dropdown, Input, InputNumber, Menu, Modal, Radio, Select,
  Tabs,
  TimePicker,
} from 'ant-design-vue'
import 'ant-design-vue/dist/reset.css'
import dayjs from 'dayjs'
import 'dayjs/locale/zh-cn'
import './theme/tokens.css'
import './theme/base.css'
import App from './App.vue'
import { zh } from './locale/zh-CN'
import { router } from './router'
import { boot } from './session'

dayjs.locale('zh-cn')
document.title = zh.name.app

createApp(App)
  .use(router)
  .use(ConfigProvider)
  .use(Button)
  .use(Drawer)
  .use(Dropdown)
  .use(Menu)
  .use(Input)
  .use(InputNumber)
  .use(Radio)
  .use(Checkbox)
  .use(DatePicker)
  .use(TimePicker)
  .use(Modal)
  .use(AutoComplete)
  .use(Select)
  .use(Tabs)
  .mount('#app')

void boot()
