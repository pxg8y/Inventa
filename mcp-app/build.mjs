import * as esbuild from "esbuild";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const outPath = path.resolve(__dirname, "../src/inventa/static/mcp_app.html");

const bundle = await esbuild.build({
  entryPoints: [path.resolve(__dirname, "app.js")],
  bundle: true,
  minify: true,
  format: "iife",
  target: ["es2022"],
  write: false,
});

const jsCode = bundle.outputFiles[0].text;

const html = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>Inventa Explorer</title>
<style>
  :root {
    color-scheme: light dark;
    --bg: var(--color-background-primary, #0f172a);
    --surface: var(--color-background-secondary, #1e293b);
    --border: var(--color-border-primary, rgba(148, 163, 184, 0.22));
    --fg: var(--color-text-primary, #f8fafc);
    --muted: var(--color-text-secondary, #94a3b8);
    --accent: var(--color-ring-info, #38bdf8);
    --font: var(--font-sans, system-ui, -apple-system, sans-serif);
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    padding: 10px;
    background: var(--bg);
    color: var(--fg);
    font-family: var(--font);
    font-size: 13px;
    line-height: 1.45;
  }
  .mono { font-family: ui-monospace, Consolas, monospace; font-variant-numeric: tabular-nums; }
  .shell, .stack { display: flex; flex-direction: column; gap: 10px; }
  .card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 12px;
  }
  .title { margin: 0 0 2px; font-size: 16px; }
  .muted { color: var(--muted); font-size: 12px; }
  .summary { font-size: 12.5px; }
  .toolbar, .pill-row, .tabbar { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
  .input {
    flex: 1;
    min-width: 160px;
    padding: 6px 10px;
    border-radius: 8px;
    border: 1px solid var(--border);
    background: var(--bg);
    color: var(--fg);
  }
  .btn, .pill, .tab {
    padding: 5px 10px;
    border-radius: 8px;
    border: 1px solid var(--border);
    background: var(--bg);
    color: var(--fg);
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
  }
  .pill.active, .tab.active {
    border-color: var(--accent);
    color: var(--accent);
  }
  .table-scroll { overflow-x: auto; border: 1px solid var(--border); border-radius: 8px; }
  table { width: 100%; border-collapse: collapse; font-size: 12px; }
  th, td { text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--border); }
  .note { padding: 8px; border-radius: 8px; border: 1px solid var(--border); background: var(--bg); }
  .preview-img { max-width: 100%; height: auto; border-radius: 6px; background: #fff; }
  .err { border-color: #f43f5e; color: #fda4af; }
</style>
</head>
<body>
<div id="mcpAppRoot"></div>
<script>${jsCode}</script>
</body>
</html>`;

fs.writeFileSync(outPath, html, "utf-8");
console.log(`Built ${outPath} (${Buffer.byteLength(html)} bytes)`);
