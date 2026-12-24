import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  build: {
    // Fast esbuild minification + split vendor chunks for smaller initial load & better caching
    sourcemap: false,
    minify: 'esbuild',
    chunkSizeWarningLimit: 500,
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (!id.includes('node_modules')) return;
          if (id.includes('react-dom') || id.includes('react-router') || /\/react\//.test(id)) {
            return 'react-vendor';
          }
          if (id.includes('@tanstack/react-query') || id.includes('axios')) {
            return 'query-vendor';
          }
          if (id.includes('html5-qrcode') || id.includes('zxing')) {
            return 'qrcode-vendor';
          }
          if (id.includes('jspdf') || id.includes('html2canvas')) {
            return 'pdf-vendor';
          }
          if (id.includes('xlsx')) {
            return 'xlsx-vendor';
          }
          if (id.includes('lucide-react')) {
            return 'icons-vendor';
          }
          if (id.includes('date-fns')) {
            return 'date-vendor';
          }
        },
      },
    },
  },
})
