// Copy WMS styles without installing dependencies or changing the reference project.
import { createHash } from 'node:crypto';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const source = path.resolve(process.argv[2] ?? 'C:/IdeaProject/wms-web');
const target = fileURLToPath(new URL('../src/styles/wms/', import.meta.url));
const require = createRequire(path.join(source, 'package.json'));
const less = require('less');
const postcss = require('postcss');
const packageRoot = path.join(source, 'node_modules/@arco-design/web-vue');
const version = JSON.parse(await readFile(path.join(packageRoot, 'package.json'), 'utf8')).version;
await mkdir(target, { recursive: true });

const sources = [
    ['arco.css', path.join(packageRoot, 'dist/arco.css')],
    ['global.less', path.join(source, 'src/assets/style/global.less')],
];
const manifest = { source: 'wms-web', arcoVersion: version, files: [] };
for (const [name, filename] of sources) {
    const content = await readFile(filename);
    await writeFile(path.join(target, name), content);
    manifest.files.push({ file: name, source: path.relative(source, filename).replaceAll('\\', '/'),
        sha256: createHash('sha256').update(content).digest('hex') });
}

const global = await readFile(path.join(target, 'global.less'), 'utf8');
await writeFile(path.join(target, 'global.css'), (await less.render(global)).css);
const menu = await readFile(path.join(source, 'src/components/menu/index.vue'), 'utf8');
const menuStyle = menu.match(/<style scoped lang="less">([\s\S]*?)<\/style>/)[1];
await writeFile(path.join(target, 'menu.less'), menuStyle);
let menuSelectors = menuStyle.replace(/:deep\(([^)]+)\)/g, '$1');
for (const [original, replacement] of Object.entries({
    // 中台分组容器包含子菜单，悬停背景仅映射到标题，避免染色子项间隙
    '.arco-sub-menu:hover': '.app-menu-group-title:hover',
    '.arco-menu-item-selected': '.app-menu-item.is-active', '.arco-menu-inline-header': '.app-menu-group-title',
    '.arco-menu-inner': '.app-menu', '.arco-menu-icon': 'svg',
    '.arco-sub-menu': '.app-menu-group', '.arco-menu-item': '.app-menu-item',
})) menuSelectors = menuSelectors.replaceAll(original, replacement);
await writeFile(path.join(target, 'menu.css'), (await less.render(`.app-sidebar { ${menuSelectors} }`)).css);
manifest.files.push({ file: 'menu.less', source: 'src/components/menu/index.vue (scoped style)',
    sha256: createHash('sha256').update(menuStyle).digest('hex') });

// Only translate selectors; declaration values remain the WMS originals.
const aliases = {
    '.arco-input-wrapper .arco-input.arco-input-size-medium': '.ui-input',
    '.arco-input-wrapper .arco-input::placeholder': '.ui-input::placeholder',
    '.arco-input-wrapper .arco-input[disabled]::placeholder': '.ui-input:disabled::placeholder',
    '.arco-select-dropdown .arco-select-option-selected': '.ui-select option:checked',
    '.arco-select-dropdown .arco-select-option-disabled': '.ui-select option:disabled',
    '.arco-select-dropdown .arco-select-option-active': '.ui-select option:focus',
    '.arco-select-dropdown .arco-select-option': '.ui-select option',
    '.arco-btn-primary': '.ui-button--primary', '.arco-btn-secondary': '.ui-button--secondary',
    '.arco-btn-text': '.ui-button--ghost', '.arco-btn-disabled': '.ui-button:disabled',
    '.arco-btn-size-medium': '.ui-button', '.arco-btn-loading': '.ui-button[aria-busy="true"]',
    '.arco-btn': '.ui-button', '.arco-input-wrapper': '.ui-input',
    '.arco-input-disabled': ':disabled', '.arco-input-error': '[aria-invalid="true"]',
    '.arco-input-focus': ':focus', '.arco-select-view-single': '.ui-select',
    '.arco-select-view-size-medium': '.ui-select', '.arco-select-view-disabled': ':disabled',
    '.arco-select-view-focus': ':focus', '.arco-select-view-single-focus': ':focus',
    '.arco-select-view-error': '[aria-invalid="true"]',
    '.arco-textarea-wrapper': '.ui-textarea', '.arco-textarea-error': '[aria-invalid="true"]',
    '.arco-textarea-disabled': ':disabled', '.arco-textarea-focus': ':focus',
    '.arco-modal-header .arco-modal-title': '.ui-modal-header h2',
    '.arco-modal-header': '.ui-modal-header', '.arco-modal-title': '.ui-modal-header h2',
    '.arco-modal-body': '.ui-modal-body', '.arco-modal-footer': '.ui-modal-footer', '.arco-modal': '.ui-modal',
    '.arco-menu-light': '.app-menu', '.arco-menu-vertical': '.app-menu', '.arco-menu-inline-header': '.app-menu-group-title',
    '.arco-menu-item': '.app-menu-item', '.arco-menu-selected': '.is-active', '.arco-menu': '.app-menu',
    '.arco-dropdown-option-disabled': '.app-tab-actions-panel button:disabled', '.arco-dropdown-option': '.app-tab-actions-panel button',
    '.arco-dropdown': '.app-tab-actions-panel',
    '.arco-table-element': '.ui-table', '.arco-table-th': '.ui-table th', '.arco-table-td': '.ui-table td',
    '.arco-table-cell': ':is(.ui-table th, .ui-table td)', '.arco-table-tr': '.ui-table tr',
    '.arco-table': '.table-scroll', '.arco-tag-size-medium': '.ui-tag', '.arco-tag': '.ui-tag',
    '.arco-checkbox-checked .arco-checkbox-icon': '.app-shell input[type="checkbox"]:checked',
    '.arco-checkbox-disabled .arco-checkbox-icon': '.app-shell input[type="checkbox"]:disabled',
    '.arco-checkbox-icon': '.app-shell input[type="checkbox"]',
};
const substitutions = Object.entries(aliases).sort(([a], [b]) => b.length - a.length);
const rules = postcss.root();
const arco = postcss.parse(await readFile(path.join(target, 'arco.css'), 'utf8'));
arco.walkRules(rule => {
    if (rule.parent.type !== 'root' || !rule.selector.includes('.arco-')) return;
    const selectors = rule.selectors.map(selector => {
        for (const [original, replacement] of substitutions) {
            selector = selector.replace(new RegExp(original.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '(?![\\w-])', 'g'), replacement);
        }
        return selector;
    }).filter(selector => !selector.includes('.arco-'));
    if (selectors.length) rules.append(rule.clone({ selector: [...new Set(selectors)].join(',\n') }));
});
await writeFile(path.join(target, 'components.css'),
    '/* Generated from WMS Arco CSS: selectors adapted, declarations unchanged. */\n' + rules.toString());
await writeFile(path.join(target, 'sources.json'), JSON.stringify(manifest, null, 2) + '\n');
console.log(`Copied WMS Arco ${version} and project styles; generated workspace selector bindings.`);
