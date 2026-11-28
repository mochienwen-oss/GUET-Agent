import { fileURLToPath, URL } from 'node:url'
import { defineConfig, loadEnv } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  return {
    plugins: [vue()],
    resolve: {
      alias: {
        // 唯一别名：@ -> src。新代码一律用别名，禁止 ../../../ 这种相对路径穿越。
        '@': fileURLToPath(new URL('./src', import.meta.url)),
      },
    },
    server: {
      port: 3000,
      // Windows 上编辑器的原子写会短暂生成 ".<name>.<pid>.<uuid>.tmpdir/" 目录，
      // chokidar 一旦 watch 到里面的临时文件就 EBUSY 整个崩掉（dev server 直接退出）。
      // 这类临时目录不属于源码，直接忽略即可。
      watch: { ignored: ['**/*.tmpdir/**', '**/.*.tmp'] },
      proxy: {
        '/api': {
          target: env.VITE_API_TARGET || 'http://localhost:8080',
          changeOrigin: true,
        },
      },
    },
    build: {
      target: 'es2020',
      sourcemap: false,
      // 首屏预算：见 docs/frontend/02-tech-stack.md §性能预算
      rollupOptions: {
        output: {
          manualChunks: {
            'vendor-vue': ['vue', 'vue-router', 'pinia'],
            'vendor-ui': ['element-plus'],
            'vendor-markdown': ['marked', 'dompurify', 'katex'],
          },
        },
      },
    },
  }
})
