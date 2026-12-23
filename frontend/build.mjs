// Deterministic production build script for Vercel (zero external deps).
// Injects ONLY the public backend API base URL — never any API keys or secrets.

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const rootDir = path.resolve(__dirname, "..");
const distDir = path.join(__dirname, "dist");
const fontsSrc = path.join(rootDir, "fonts");

const rawBase =
  process.env.ANANTVERSE_API_BASE_URL ||
  process.env.VITE_API_BASE_URL ||
  process.env.NEXT_PUBLIC_API_BASE_URL ||
  "";
const apiBaseUrl = rawBase.trim().replace(/\/+$/, "");

if (fs.existsSync(distDir)) {
  fs.rmSync(distDir, { recursive: true, force: true });
}
fs.mkdirSync(distDir, { recursive: true });

function copyDir(src, dst) {
  if (!fs.existsSync(src)) return;
  fs.mkdirSync(dst, { recursive: true });
  for (const entry of fs.readdirSync(src, { withFileTypes: true })) {
    const s = path.join(src, entry.name);
    const d = path.join(dst, entry.name);
    if (entry.isDirectory()) copyDir(s, d);
    else fs.copyFileSync(s, d);
  }
}

for (const file of ["index.html", "styles.css", "app.js"]) {
  fs.copyFileSync(path.join(__dirname, file), path.join(distDir, file));
}

copyDir(path.join(__dirname, "vendor"), path.join(distDir, "vendor"));
copyDir(fontsSrc, path.join(distDir, "fonts"));

const configJs = `// Auto-generated at build time by frontend/build.mjs
window.__ANANTVERSE_CONFIG__ = ${JSON.stringify({ API_BASE_URL: apiBaseUrl }, null, 2)};
`;
fs.writeFileSync(path.join(distDir, "config.js"), configJs, "utf8");

console.log(`[ANANTVERSE] Built frontend/dist (API_BASE_URL=${apiBaseUrl || "<same-origin>"})`);
