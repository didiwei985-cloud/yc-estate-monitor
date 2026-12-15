import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  build: {
    license: { fileName: 'THIRD-PARTY-LICENSES.md' },
    rollupOptions: {
      output: {
        manualChunks: {
          'chart-renderer': ['zrender'],
        }
      }
    }
  },
  server: {
    host: '127.0.0.1',
    port: 17942,
    strictPort: true,
    proxy: {
      '/api': 'http://127.0.0.1:17940',
      '/health': 'http://127.0.0.1:17940'
    }
  }
})
