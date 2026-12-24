import { defineConfig } from 'vite';
export default defineConfig({
  base: './',
  worker: { format: 'es' },
  plugins: [{
    name: 'development-csp',
    apply: 'serve',
    transformIndexHtml: html => html
      .replace("style-src 'self'", "style-src 'self' 'unsafe-inline'")
      .replace("connect-src 'self'", "connect-src 'self' ws://127.0.0.1:* ws://localhost:*"),
  }],
  server: { fs: { deny: ['**/temp/**', '**/foerdermaterial/**', '**/.*/**'] } },
});
