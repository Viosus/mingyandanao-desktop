// 明言大脑网页版前端的打包配置（2026-10-26 网页版第 0 期）。
// - base './'：同一份产物挂在 /brain/jxqc/、/brain/mzy/ 下都能用（路由用 hash，接口走相对路径 api/…）；
// - 公司 logo 直接从电脑版的 ui/assets 取（只此一份），开发时要放开仓库根的读权限；
// - 开发时 /api 转给本机的服务端（BRAIN_WEB_API，缺省 http://127.0.0.1:8660）。
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

const repoRoot = fileURLToPath(new URL('../..', import.meta.url))

export default defineConfig({
  base: './',
  plugins: [vue()],
  server: {
    fs: { allow: [repoRoot] },
    proxy: {
      '/api': { target: process.env.BRAIN_WEB_API || 'http://127.0.0.1:8660', changeOrigin: false },
    },
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    target: ['chrome109', 'edge109'],
    chunkSizeWarningLimit: 2500,
  },
})
