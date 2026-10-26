// Ant Design Vue 的主题：颜色全取 tokens.ts（由 bll/widgets/theme.py 生成），这里只是对上 antd 的名字（2026-10-26）。
// 强调色只有一支 accent.primary（电脑版 2026-09-15 起的纪律，tests/test_single_accent.py 锁着色相）。
import { theme as antdTheme } from 'ant-design-vue'
import { DARK, LIGHT, RADIUS } from './tokens'

export const FONT_FAMILY = '"Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", "Source Han Sans SC", sans-serif'

export function antTheme(mode: string, fontScale: number) {
  const t = mode === 'dark' ? DARK : LIGHT
  return {
    algorithm: mode === 'dark' ? antdTheme.darkAlgorithm : antdTheme.defaultAlgorithm,
    token: {
      colorPrimary: t['accent.primary'],
      colorInfo: t['state.info'],
      colorError: t['state.error'],
      colorWarning: t['state.warn'],
      colorBgBase: t['bg.app'],
      colorBgLayout: t['bg.app'],
      colorBgContainer: t['bg.input'],
      colorBgElevated: t['menu.bg'],
      colorText: t['text.primary'],
      colorTextSecondary: t['text.secondary'],
      colorTextTertiary: t['text.hint'],
      colorTextQuaternary: t['text.faint'],
      colorBorder: t['border.ctrl'],
      colorBorderSecondary: t['border.subtle'],
      borderRadius: RADIUS.button,
      borderRadiusLG: RADIUS.card,
      fontSize: Math.round(16 * (fontScale || 1)),
      fontFamily: FONT_FAMILY,
    },
  }
}
