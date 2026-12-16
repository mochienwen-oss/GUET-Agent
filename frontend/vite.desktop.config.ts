import { fileURLToPath, URL } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

const path = (value: string) => fileURLToPath(new URL(value, import.meta.url))

const desktopLight = {
  postcssPlugin:'guet-desktop-light-css',
  AtRule(rule: any) {
    if (/prefers-color-scheme\s*:\s*dark/i.test(rule.params)) rule.remove()
  },
  Declaration(declaration: any) {
    if (declaration.prop === 'color-scheme' && declaration.value !== 'light') declaration.value = 'light'
  },
  Rule(rule: any) {
    let selectors: string[] = rule.selectors
    if (!selectors) return
    selectors = selectors.map(selector => selector.replace(/:not\(\[data-theme=(?:['"]dark['"]|dark)\]\)/gi, ''))
      .filter(selector => !/\[data-theme\s*=\s*(?:['"]dark['"]|dark)\]|(?:^|[\s>+~])(?:html)?\.dark(?:\b|$)/i.test(selector))
    if (!selectors.length) rule.remove()
    else if (selectors.join(",") !== rule.selectors.join(",")) rule.selectors = selectors
  },
}

export default defineConfig({
  base:'./',
  plugins:[vue()],
  css:{postcss:{plugins:[desktopLight]}},
  resolve:{alias:{'@':path('./src')}},
  build:{outDir:'dist-desktop',emptyOutDir:true,target:'es2020',rollupOptions:{input:path('./desktop.html')}},
})
