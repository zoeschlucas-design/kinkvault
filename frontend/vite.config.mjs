// Vite build for the KinkVault frontend (replaces CRA/craco).
// Keeps the CRA output contract: build/ directory, build/index.html, and
// static/js + static/css asset paths. The production build copies this file
// into the generated .cloud-native/frontend via cloudflare_build.py.
import { defineConfig, transformWithOxc } from "vite";
import react from "@vitejs/plugin-react";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.dirname(fileURLToPath(import.meta.url));

// CRA allowed JSX inside .js files (App.js, index.js, AuthContext.js). Teach
// Vite's oxc transform to treat src/**/*.js as JSX before import analysis.
const jsxInJsFiles = {
  name: "kv-jsx-in-js-files",
  enforce: "pre",
  async transform(code, id) {
    const file = id.split("?")[0];
    if (!/\/src\/.*\.js$/.test(file)) return null;
    return transformWithOxc(code, file, { lang: "jsx", jsx: { runtime: "automatic" } });
  },
};

export default defineConfig(({ mode }) => ({
  root,
  plugins: [jsxInJsFiles, react()],
  resolve: {
    alias: { "@": path.resolve(root, "src") },
  },
  define: {
    // CRA exposed REACT_APP_* variables; the app reads process.env.REACT_APP_BACKEND_URL.
    "process.env.REACT_APP_BACKEND_URL": JSON.stringify(process.env.REACT_APP_BACKEND_URL || ""),
    "process.env.NODE_ENV": JSON.stringify(mode === "production" ? "production" : "development"),
    "process.env.PUBLIC_URL": JSON.stringify(""),
  },
  optimizeDeps: {
    rolldownOptions: {},
    esbuildOptions: { loader: { ".js": "jsx" } },
  },
  build: {
    outDir: "build",
    emptyOutDir: true,
    sourcemap: false,
    rollupOptions: {
      output: {
        entryFileNames: "static/js/[name].[hash].js",
        chunkFileNames: "static/js/[name].[hash].chunk.js",
        assetFileNames: (info) => {
          const name = (info.names && info.names[0]) || info.name || "";
          return /\.css$/.test(name) ? "static/css/[name].[hash][extname]" : "static/media/[name].[hash][extname]";
        },
      },
    },
  },
}));
