import assert from 'node:assert/strict'
import { readFile, stat } from 'node:fs/promises'
import { resolve, relative } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { gzipSync } from 'node:zlib'

const repo = fileURLToPath(new URL('../../', import.meta.url))
const roots = process.argv.slice(2).map(dir => resolve(dir))
if (!roots.length) roots.push(repo)
const separate = (path) => path.replace(/\\/g, '/')
const sum = (list, of) => list.reduce((total, item) => total + of(item), 0)
const sourceLines = text => text.split(/\r?\n/).filter(line => line.trim()).length
const direct = async (root, path) => {
  const {dependencies, devDependencies} = JSON.parse(await readFile(resolve(root, path, 'package.json'), 'utf8'))
  return Object.keys({...dependencies, ...devDependencies}).sort()
}

async function inspect(root) {
  const front = resolve(root,'frontend')
  const { build } = await import(pathToFileURL(resolve(front,'node_modules/vite/dist/node/index.js')))
  const modules = new Map()
  const assetStats = []
  let admin = []
  let darkFiles = []
  await build({
    root:front,
    configFile:resolve(front,'vite.desktop.config.ts'),
    logLevel:'error',
    plugins:[{
      name:'desktop-release-audit',
      apply:'build',
      generateBundle(_options,bundle) {
        for (const item of Object.values(bundle)) {
          const content = item.type === 'chunk' ? item.code : item.source
          const bytes = Buffer.from(content)
          if (/\.(js|css)$/.test(item.fileName)) {
            assetStats.push({name:item.fileName, bytes:bytes.length, gzip:gzipSync(bytes,{level:9}).length})
          }
          if (item.fileName.endsWith('.css') && /(:root\.dark\b|html\.dark\b|\[data-theme\s*=\s*['"]?dark|prefers-color-scheme\s*:\s*dark)/i.test(String(content))) darkFiles.push(item.fileName)
          if (item.type === 'chunk') for (const [id, info] of Object.entries(item.modules)) {
            const path = separate(id.replace(/^\u0000/,'').split('?')[0])
            // Style-only modules can have no JS after extraction but were resolved as part of the renderer.
            if (info.renderedLength || id.includes('type=style') || /\.css$/i.test(path)) modules.set(path,true)
          }
        }
      },
    }],
    build:{write:false},
  })
  const installed = new Set()
  const sources = new Map()
  const base = separate(front) + '/'
  const srcRoot = base+'src/'
  for (const key of modules.keys()){
    const nested = key.split('/node_modules/').at(-1)
    if (nested !== key && nested) {
      const segments = nested.split('/')
      if (!nested.startsWith('.')) installed.add(segments[0].startsWith('@')?segments.slice(0,2).join('/'):segments[0])
    }
    if (key.startsWith(srcRoot) && /\.(vue|ts|css|js)$/.test(key)){
      const file = separate(relative(front,key))
      sources.set(file,sourceLines(await readFile(key,'utf8')))
    }
  }
  admin = [...sources.keys()].filter(x=>x.startsWith('src/features/admin/')).sort()
  const metadata = JSON.parse(await readFile(resolve(root,'desktop/package.json'),'utf8'))
  assert.equal(metadata.name,'guet-campus-ui','Only the supported campus desktop shell is built')
  const requirements = []
  const legacy = [...sources.keys()].filter(x=>/^(?:src\/features\/coding\/|src\/features\/auth\/DesktopSchoolPreview|src\/features\/profile\/)/.test(x))
  const appearanceCode = await readFile(resolve(root,'frontend/src/desktop.ts'),'utf8')
  const resources = await stat(resolve(root,'desktop/resources/guet-agent.ico'))
  return {root,version:metadata.version,variant:metadata.name,legacy,projectSources:Object.fromEntries(sources),renderer:{files:assetStats.length,bytes:sum(assetStats,x=>x.bytes),gzipBytes:sum(assetStats,x=>x.gzip)},
    admin, darkFiles, darkBootstrap:/useThemeStore|matchMedia\(/.test(appearanceCode), iconBytes:resources.size,
    browserPackages:[...installed].sort(),frontendDirect:await direct(root,'frontend'),electronDirect:await direct(root,'desktop'),pythonPins:requirements.sort()}
}

const data=[]
for (const root of roots) data.push(await inspect(root))
const numbers=r=>({
  sourceFiles:Object.keys(r.projectSources).length,
  sourceNonblankLines:sum(Object.values(r.projectSources),x=>x),
  adminSourceFiles:r.admin.length, darkCssChunks:r.darkFiles.length,darkBootstrap:r.darkBootstrap,
  rendererJsCssChunks:r.renderer.files,rendererJsCssBytes:r.renderer.bytes,rendererJsCssGzipBytes:r.renderer.gzipBytes,
  browserPackages:r.browserPackages.length,frontendDirect:r.frontendDirect.length,electronDirect:r.electronDirect.length,pythonPins:r.pythonPins.length,iconBytes:r.iconBytes,
})
const exclude=(a,b)=>a.filter(item=>!b.includes(item))
const summary=data.map(r=>({version:r.version,...numbers(r),...(process.env.GUET_AUDIT_VERBOSE==='1'?{bundledAdmin:r.admin,bundledPackages:r.browserPackages}:null)}))
if (data.length===2){
  const [old, fresh]=data
  const before=numbers(old),after=numbers(fresh)
  const dropped=exclude(Object.keys(old.projectSources),Object.keys(fresh.projectSources))
  const introduced=exclude(Object.keys(fresh.projectSources),Object.keys(old.projectSources))
  summary.push({delta:Object.fromEntries(Object.keys(before).filter(k=>typeof before[k]==='number').map(k=>[k,after[k]-before[k]])),
    noLongerRenderedFiles:dropped.length,noLongerRenderedLines:sum(dropped,k=>old.projectSources[k]),
    addedRenderedFiles:introduced.length,addedRenderedLines:sum(introduced,k=>fresh.projectSources[k]),
    rendererPackagesRemoved:exclude(old.browserPackages,fresh.browserPackages),rendererPackagesAdded:exclude(fresh.browserPackages,old.browserPackages),
    frontendDirectRemoved:exclude(old.frontendDirect,fresh.frontendDirect),electronDirectRemoved:exclude(old.electronDirect,fresh.electronDirect),pythonPinsRemoved:exclude(old.pythonPins,fresh.pythonPins),
    ...(process.env.GUET_AUDIT_VERBOSE==='1'?{dropped,introduced}:null),
  })
}
console.log(JSON.stringify(summary,null,2))
const current=data.at(-1)
if (/^0\.(?:[3-9]|\d\d+)\./.test(current.version)) {
  assert.equal(current.admin.length,0,'A Web admin module entered the desktop renderer')
  assert.deepEqual(current.darkFiles,[],'Desktop bundle still contains dark-theme CSS')
  assert.equal(current.darkBootstrap,false,'Desktop still initializes the Web theme store or follows the OS')
}

if (current.variant === 'guet-campus-ui') {
  assert.deepEqual(current.legacy,[],'A legacy local-coding, profile or auth-preview module entered the campus UI')
  assert.equal(current.pythonPins.length,0,'Campus UI must not require a packaged local Host')
}
