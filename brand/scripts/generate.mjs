// Build-time only. The deployed Python Worker serves the committed bytes.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';
import { Resvg, initWasm } from '@resvg/resvg-wasm';

const root = fileURLToPath(new URL('../../', import.meta.url));
const require = createRequire(import.meta.url);
const check = process.argv.includes('--check');
const read = name => fs.readFileSync(path.join(root, name));
const json = value => JSON.stringify(value, null, 2) + '\n';
const sha = input => createHash('sha256').update(input).digest('hex');
const tokens = JSON.parse(read('brand/tokens.json'));
const provenance = JSON.parse(read('brand/provenance.json'));
await initWasm(readExternalWasm());

function readExternalWasm() {
  return fs.readFileSync(require.resolve('@resvg/resvg-wasm/index_bg.wasm'));
}

const files = new Map();
const assets = [];
const cssColors = {
  ...tokens.brand,
  'surface-dark': tokens.surface.default,
  'surface-soft': tokens.surface.soft,
};
const { obsidian, mint, mist } = tokens.brand;
assert.equal(sha([obsidian, mint, mist].join('\n')), provenance.corePaletteSha256, 'Approved palette mismatch');
const { mark, wordmark } = provenance.geometry;

function geometry(source) {
  const svg = read(source.file).toString('utf8');
  assert.equal(svg.match(/viewBox="([^"]+)"/)?.[1], source.viewBox);
  const paths = [...svg.matchAll(/<path\s+[^>]*?\bd="([^"]+)"[^>]*\/>/g)].map(m => m[1]);
  assert.deepEqual(paths.map(sha), source.pathSha256, 'Approved path mismatch: ' + source.file);
  return paths;
}

const [guardianPath, gatePath] = geometry(mark);
const [wordPath] = geometry(wordmark);
const outline = (id, d, fill) => `<path id="${id}" fill="${fill}" d="${d}"/>`;
const markArt = color => outline('guardian', guardianPath, color) + outline('gate', gatePath, mint);
const wordArt = color => outline('wordmark', wordPath, color);
const group = (transform, art) => `<g transform="${transform}">${art}</g>`;
const rect = (width, height, color, radius = 0) =>
  `<rect width="${width}" height="${height}" rx="${radius}" fill="${color}"/>`;
const svg = (box, label, art) =>
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${box}" role="img" aria-label="${label}">\n  <title>${label}</title>\n  ${art}\n</svg>\n`;

function asset(file, content, purpose, background, dimensions, url, status = 'generated') {
  files.set(file, content);
  const format = path.extname(file).slice(1);
  assets.push({ file, status, purpose, background, format, dimensions, ...(url && { url }) });
}

// Only d and viewBox are design inputs. SVG paint is synchronized from the tokens,
// including on the standalone master previews themselves.
asset(mark.file, svg(mark.viewBox, 'VetAgent master mark V1.1', markArt(obsidian)),
      'Authoritative guardian and Mint gate paths', 'light', [300, 200], null, 'source geometry');
asset(wordmark.file, svg(wordmark.viewBox, 'VetAgent outlined wordmark', wordArt(obsidian)),
      'Authoritative outlined lettering', 'light', [468.623, 96], null, 'source geometry');

function lockup(color) {
  return group('translate(0 0) scale(0.600000)', markArt(color)) +
         group('translate(206.000 31.000) scale(0.604167)', wordArt(color));
}

for (const [background, ink] of [['light', obsidian], ['dark', mist]]) {
  const suffix = 'on-' + background;
  for (const [name, box, label, art, dimensions] of [
    ['mark', mark.viewBox, 'brand mark', markArt(ink), [300, 200]],
    ['wordmark', wordmark.viewBox, 'outlined wordmark', wordArt(ink), [468.623, 96]],
    ['lockup', '0 0 489.127 120', 'horizontal logo', lockup(ink), [489.127, 120]],
    ['stacked', '0 0 214.786 204', 'stacked logo',
      group('translate(2.393 0) scale(0.700000)', markArt(ink)) +
      group('translate(0 160) scale(0.458333)', wordArt(ink)), [214.786, 204]],
  ]) {
    const fileName = `${name}-${suffix}.svg`;
    asset('brand/logos/' + fileName, svg(box, 'VetAgent ' + label, art), label,
          background, dimensions, ['mark', 'lockup'].includes(name) ? '/brand/' + fileName : null);
  }
}

function raster(vector, width, height) {
  const renderer = new Resvg(vector, { fitTo: { mode: 'width', value: width }, font: { loadSystemFonts: false } });
  try {
    const image = renderer.render();
    try {
      assert.equal(image.width, width);
      assert.equal(image.height, height);
      return Buffer.from(image.asPng());
    } finally { image.free(); }
  } finally { renderer.free(); }
}

// The unchanged mark sits inside its original square avatar layout. For app icons,
// the opaque square and slightly wider margins protect it under a circular OS mask.
const avatar = svg('0 0 1024 1024', 'VetAgent avatar',
  rect(1024, 1024, obsidian, 224) + group('translate(152 272) scale(2.4)', markArt(mist)));
const app = svg('0 0 1024 1024', 'VetAgent app icon',
  rect(1024, 1024, obsidian) + group('translate(194 300) scale(2.12)', markArt(mist)));
asset('brand/icons/social-avatar.svg', avatar, 'Square profile image', 'self-contained', [1024, 1024]);
asset('brand/icons/app.svg', app, 'Opaque app icon with mask-safe artwork', 'self-contained', [1024, 1024]);
for (const [file, vector, size, purpose, url] of [
  ['brand/icons/social-avatar.png', avatar, 1024, 'Social profile', null],
  ['brand/icons/mcp-icon.png', avatar, 512, 'MCP directory profile', '/brand/mcp-icon.png'],
  ['assets/logo-400.png', avatar, 400, 'Organization and existing directory image', '/brand/logo-400.png'],
  ['brand/icons/apple-touch-icon.png', app, 180, 'Apple touch icon', '/apple-touch-icon.png'],
  ['brand/icons/icon-192.png', app, 192, 'Web app manifest', '/brand/icon-192.png'],
  ['brand/icons/icon-512.png', app, 512, 'Web app manifest', '/brand/icon-512.png'],
]) {
  asset(file, raster(vector, size, size), purpose, 'self-contained', [size, size], url);
}

const favicon = svg('0 0 512 512', 'VetAgent favicon',
  rect(512, 512, obsidian, 110) + group('translate(76 136) scale(1.2)', markArt(mist)));
asset('brand/icons/favicon.svg', favicon, 'Browser tab', 'self-contained', [512, 512], '/favicon.svg');
// An ICONDIR followed by its directory entries and lossless PNG data for each size.
const sizes = [16, 32, 48];
const header = Buffer.alloc(6 + sizes.length * 16);
header.writeUInt16LE(1, 2);
header.writeUInt16LE(sizes.length, 4);
const frames = [];
let offset = header.length;
for (const [i, size] of sizes.entries()) {
  const png = raster(favicon, size, size);
  const p = 6 + i * 16;
  header[p] = header[p + 1] = size;
  header.writeUInt16LE(1, p + 4);
  header.writeUInt16LE(32, p + 6);
  header.writeUInt32LE(png.length, p + 8);
  header.writeUInt32LE(offset, p + 12);
  frames.push(png);
  offset += png.length;
  asset(`brand/icons/favicon-${size}.png`, png, 'Native-size favicon proof', 'self-contained', [size, size]);
}
asset('brand/icons/favicon.ico', Buffer.concat([header, ...frames]), 'Legacy browser tab',
      'self-contained', sizes.map(n => [n, n]), '/favicon.ico');

// Identity-only editorial crops keep the outline inside the common center crop.
// No new product claims, taglines, fonts or platform-dependent text rendering.
for (const [name, width, height, file, url] of [
  ['og-image', 1200, 630, 'assets/og-preview.png', '/og.png'],
  ['github-preview', 1280, 640, 'brand/social/github-preview.png', null],
]) {
  const scale = 1.76;
  const x = ((width - 489.127 * scale) / 2).toFixed(3);
  const y = ((height - 120 * scale) / 2).toFixed(3);
  const image = svg(`0 0 ${width} ${height}`, 'VetAgent', rect(width, height, obsidian) +
    group(`translate(${x} ${y}) scale(${scale})`, lockup(mist)));
  const purpose = name === 'og-image' ? 'Open Graph and X large card' : 'GitHub repository social preview';
  asset('brand/social/' + name + '.svg', image, purpose, 'self-contained', [width, height]);
  asset(file, raster(image, width, height), purpose, 'self-contained', [width, height], url);
}

function styleVariables(values) {
  return Object.entries(values).map(([name, value]) => {
    const alias = String(value).match(/^\{([\w-]+)\}$/);
    if (alias) assert.ok(Object.hasOwn(cssColors, alias[1]), 'Unknown color reference: ' + value);
    return `  --va-${name}: ${alias ? 'var(--va-' + alias[1] + ')' : value};`;
  }).join('\n');
}
const baseCss = {
  ...cssColors, 'font-display': tokens.font.display, 'font-body': tokens.font.body,
};
for (const [prefix, values] of [['weight', tokens.font.weight], ['space', tokens.space], ['radius', tokens.radius]]) {
  for (const [name, value] of Object.entries(values)) baseCss[prefix + '-' + name] = value;
}
const light = styleVariables(tokens.theme.light);
const dark = styleVariables(tokens.theme.dark);
const css = '/* Generated from brand/tokens.json. */\n' +
  `:root {\n${styleVariables(baseCss)}\n${light}\n}\n` +
  `@media (prefers-color-scheme: dark) {\n:root:not([data-theme="light"]) {\n${dark}\n}\n}\n` +
  `[data-theme="dark"] {\n${dark}\n}\n[data-theme="light"] {\n${light}\n}\n`;
asset('brand/tokens.css', css, 'Theme, interaction and risk variables', 'both', null, '/brand/tokens.css');

const mime = { png: 'image/png', ico: 'image/x-icon', svg: 'image/svg+xml', css: 'text/css; charset=utf-8' };
let module = '"""Generated from brand/manifest.json sources. See brand/scripts/generate.mjs."""\n\n' +
  'from base64 import b64decode\n\n\n_ASSETS = {\n';
for (const { file, url, format } of assets.filter(a => a.url)) {
  const encoded = Buffer.from(files.get(file)).toString('base64').match(/.{1,100}/g);
  module += `    "${url}": ("${mime[format]}", (\n` + encoded.map(s => `        b"${s}"\n`).join('') + '    )),\n';
}
module += '}\n\n\ndef get_asset(path):\n    """Return (content type, bytes) for this exact public path."""\n' +
  '    item = _ASSETS.get(path)\n    if item is None:\n        return None\n    return item[0], b64decode(item[1])\n';
files.set('src/brand_assets.py', module);

files.set('brand/manifest.json', json({
  brand: 'VetAgent', brandVersion: provenance.brandVersion, masterMarkVersion: provenance.markVersion,
  sources: { mark: mark.file, wordmark: wordmark.file, tokens: 'brand/tokens.json', provenance: 'brand/provenance.json' },
  colors: Object.fromEntries(Object.keys(tokens.brand).map(name => [name, 'tokens.json#/brand/' + name])),
  typography: { wordmark: 'Owner-supplied outlines based on Inter Display ExtraBold', userInterface: 'tokens.json#/font' },
  commands: { install: 'npm --prefix brand ci --ignore-scripts --no-audit --no-fund',
              generate: 'npm --prefix brand run generate', check: 'npm --prefix brand run check' },
  preview: 'brand/previews/index.html', runtimeModule: 'src/brand_assets.py',
  dimensions: 'Width and height in pixels for raster output, viewBox units for vectors; ICO lists its frames.',
  assets,
}));

const errors = [];
for (const [file, content] of files) {
  const dest = path.join(root, file);
  const existing = fs.existsSync(dest) ? fs.readFileSync(dest) : null;
  const matches = existing !== null && (typeof content === 'string'
    ? existing.toString('utf8').replaceAll('\r\n', '\n') === content : existing.equals(content));
  if (matches) continue;
  if (check) errors.push(file);
  else {
    fs.mkdirSync(path.dirname(dest), { recursive: true });
    fs.writeFileSync(dest, content);
  }
}
// The preview is a hand-authored contact sheet; use only its actual relative links.
const preview = read('brand/previews/index.html').toString('utf8');
for (const m of preview.matchAll(/(?:href|src)="([^"#]+)"/g)) {
  const link = path.resolve(root, 'brand/previews', m[1]);
  if (!fs.existsSync(link)) errors.push('Missing preview asset: ' + m[1]);
}
if (errors.length) throw new Error('Missing or stale brand files:\n' + errors.join('\n'));
console.log(`${check ? 'Verified' : 'Generated'} ${assets.length} assets from VetAgent ${provenance.markVersion}.`);
