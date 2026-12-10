import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  build: {
    rollupOptions: {
      output: {
        manualChunks: (id) => {
          // Vendor chunk for large dependencies
          if (id.includes('node_modules')) {
            if (id.includes('jspdf') || id.includes('html2canvas') || id.includes('jspdf-autotable')) {
              return 'vendor-pdf';
            }
            if (id.includes('html5-qrcode')) {
              return 'vendor-qr';
            }
            if (id.includes('react-dom')) {
              return 'vendor-react';
            }
            if (id.includes('axios') || id.includes('@tanstack')) {
              return 'vendor-api';
            }
            // Split large pages into separate chunks
            if (id.includes('InvoiceDetail') || id.includes('POS') || id.includes('POSRepair')) {
              return 'page-heavy';
            }
            return 'vendor-common';
          }
          
          // Page-specific chunks for lazy loading
          if (id.includes('src/pages/invoices')) {
            return 'page-invoices';
          }
          if (id.includes('src/pages/pos')) {
            return 'page-pos';
          }
          if (id.includes('src/pages/products')) {
            return 'page-products';
          }
          if (id.includes('src/pages/customers')) {
            return 'page-customers';
          }
        },
      },
    },
    // Optimize bundle size
    sourcemap: false,
    minify: 'terser',
    terserOptions: {
      compress: {
        drop_console: true,
        drop_debugger: true,
        passes: 3,
      },
    },
    // Adjust chunk size warnings
    chunkSizeWarningLimit: 300,
  },
})
