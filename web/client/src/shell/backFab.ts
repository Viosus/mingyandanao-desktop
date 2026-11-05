// 返回圆钮往上让开多少（2026-11-05 对齐电脑版 `MainWindow._place_back_fab` 与页面的 `back_fab_lift`）。
// 眼前那一页底下有自己的控件时（整页明言AI：输入框那一块，发送键在它右下角），那一页量好写进来，圆钮就摆在它上面；
// 离开那一页时清回 0。
import { reactive } from 'vue'

export const backFab = reactive({
  /** 像素：从工作区底边量到那一块控件的顶边 */
  lift: 0,
})
