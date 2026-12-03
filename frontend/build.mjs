import { build } from 'esbuild';
import { mkdir, readFile, rm, writeFile } from 'node:fs/promises';

await rm('dist', { recursive: true, force: true });
const result = await build({
  entryPoints: ['src/main.jsx'],
  bundle: true,
  minify: true,
  jsx: 'automatic',
  target: ['es2022'],
  outdir: 'dist/assets',
  entryNames: '[name]-[hash]',
  metafile: true,
  define: { 'process.env.NODE_ENV': '"production"' },
});
const outputs = Object.keys(result.metafile.outputs).map(file => file.slice('dist'.length));
const script = outputs.find(file => file.endsWith('.js'));
const css = outputs.find(file => file.endsWith('.css'));
const html = await readFile('index.html', 'utf8');
await mkdir('dist', { recursive: true });
await writeFile('dist/index.html', html.replace('__CSS__', css).replace('__SCRIPT__', script));
