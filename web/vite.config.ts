import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

// Python serves the pages. It finds the built files through the manifest.
export default defineConfig({
  base: '/built/',
  plugins: [react()],
  build: {
    outDir: '../app/built',
    emptyOutDir: true,
    manifest: true,
    assetsInlineLimit: 0, // Our security header allows no fonts or scripts inside other files.
    modulePreload: { polyfill: false },
    rollupOptions: { input: 'src/main.tsx' },
  },
});
