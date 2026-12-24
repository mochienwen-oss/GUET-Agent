"""Stage a fresh model-free portable release from a verified portable carrier and current sources.

Requires a freshly built Vue renderer and the local @electron/asar CLI pinned by desktop/package-lock.json.
The carrier supplies installed runtimes, licensed assets and the approved public evidence snapshot, not current app code.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parent))
from stage_campus_shared import (SOURCE, EXE, digest, regular, copied_tree, skip_runtime,
                                assert_model_free, verified_models, stamp, version_ok)


from artifact_runtime import prepare_artifact_dependencies, dependency_exclusions, install_artifact_dependencies

def stage_current(carrier, dest, renderer, asar, *, artifact_pillow_python=None, artifact_expat_dir=None):
    version=json.loads((SOURCE/'desktop/package.json').read_text(encoding='utf-8'))['version']
    for p in (carrier,renderer,asar):
        if p.resolve(strict=True)!=p:raise ValueError('use a canonical local path')
        regular(p)
    if (not version_ok(version) or carrier.name!='Campus-RAG-Windows' or
            dest.name!='Campus-RAG-Windows' or dest.parent.name!=version or dest.parent.exists() or
            carrier.parent.parent!=dest.parent.parent or dest.parent.parent.resolve(strict=True)!=dest.parent.parent):
        raise ValueError('new sibling release directory required')
    meta=json.loads((carrier/'BUILD-INFO.json').read_text(encoding='utf-8'))
    old=meta['version'];tag=version.replace('.','')
    if (not version_ok(old) or meta['delivery']!='portable' or int(old.split('.')[-1])>=int(version.split('.')[-1])
            or digest(carrier/'win-unpacked'/EXE)!=meta['exe_sha256'] or
            digest(carrier/'win-unpacked/resources/app.asar')!=meta['app_asar_sha256']):
        raise ValueError('unverified carrier')
    if not (renderer/'desktop.html').is_file():raise ValueError('compiled desktop renderer required')
    verified_models()
    artifact_plan=prepare_artifact_dependencies(carrier/'runtime/python/python.exe',artifact_pillow_python,artifact_expat_dir)
    # Exclude existing runtime artifacts already superseded by the approved current build.
    # The fresh version is not promoted until the launcher and shortcut are separately verified.
    dest.mkdir(parents=True)
    copied_tree(carrier/'win-unpacked',dest/'win-unpacked',lambda rel,names:
                {'renderer','app.asar','BUILD-INFO.json'}&set(names) if rel==Path('resources') else set())
    copied_tree(carrier/'runtime',dest/'runtime',lambda rel,names: set(skip_runtime(rel,names)) | (dependency_exclusions(rel,names) if artifact_plan else set()))
    artifact_check=install_artifact_dependencies(dest/'runtime/python/python.exe',artifact_plan)
    assert_model_free(dest)
    service=dest/'runtime/service';resources=dest/'win-unpacked/resources'
    approved=subprocess.check_output(['git','ls-files','--cached','--others','--exclude-standard','-z','--','backend'],cwd=SOURCE).decode('utf-8').split(chr(0))
    files={p.relative_to(service).as_posix() for p in service.rglob('*') if p.is_file() and
           p.suffix in {'.py','.txt','.cjs','.json','.pem'} and not 'ppt_master' in p.parts}
    files.update(n for n in approved if n.endswith('.py') and
                 n.startswith(('backend/conversations/','backend/knowledge/regulations/','backend/llm/','backend/application/','backend/artifacts/'))
                 and not Path(n).name.startswith('test_'))
    files.add('scripts/runtime/shared_regulations_models.py')
    for n in sorted(files):
        a=regular(SOURCE/n);b=service/n;b.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(a,b)
    entry=service/'scripts/runtime/start-campus-full.py'
    src=entry.read_text(encoding='utf-8')
    if '_REQUIRE_SHARED_MODELS = False' not in src or 'stamp.get("version")!="0.9.18"' not in src:raise ValueError('unexpected launcher template')
    src=src.replace('_REQUIRE_SHARED_MODELS = False','_REQUIRE_SHARED_MODELS = True').replace('0.9.18',version).replace('0918',tag)
    entry.write_text(src,encoding='utf-8',newline='\n')
    copied_tree(renderer,resources/'renderer',lambda rel,names: ())
    with tempfile.TemporaryDirectory(prefix='guet-verified-asar-') as tmp:
        root=Path(tmp);(root/'src').mkdir()
        shutil.copy2(regular(SOURCE/'desktop/package.json'),root/'package.json')
        for name in ('main','preload','campus-client','campus-services','full-chat','desk-workbench'):
            p=regular(SOURCE/'desktop/src'/f'{name}.cjs');subprocess.run(['node','--check',str(p)],check=True)
            shutil.copy2(p,root/'src'/p.name)
        subprocess.run(['node',str(asar),'pack',str(root),str(resources/'app.asar')],check=True)
    assets=dest/'runtime/regulations'
    if (digest(assets/'regulations.snapshot')!=meta['regulations_snapshot_sha256'] or
            digest(assets/'regulations.vectors.bin')!=meta['regulations_vectors_sha256']):
        raise ValueError('public evidence copy mismatch')
    current={**meta,'version':version,'variant':f'campus-rag-{tag}-local','baseline':old,
             'built_at':datetime.now(timezone.utc).isoformat(),'regulations_models':stamp(),'artifact_runtime':artifact_check,
             'app_asar_sha256':digest(resources/'app.asar'),
             'patch_sha256':{n:digest(service/n) for n in sorted(files)},
             'renderer_sha256':{p.relative_to(resources/'renderer').as_posix():digest(p) for p in (resources/'renderer').rglob('*') if p.is_file()}}
    encoded=json.dumps(current,indent=2)+'\n'
    for p in (dest/'BUILD-INFO.json',resources/'BUILD-INFO.json'):p.write_text(encoded,encoding='utf-8')
    shutil.copy2(regular(carrier/f"Start-Campus-{old.replace('.','')}.cmd"),dest/f'Start-Campus-{tag}.cmd')
    assert_model_free(dest)
    print(f'Staged {version}; runtime app files verified: {len(files)}; complete sections: {current["complete_sections"]}; no shared weights copied.',flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for arg in ('carrier','dest','renderer','asar'):p.add_argument('--'+arg,type=Path,required=True)
    for name in ('artifact-pillow-python','artifact-expat-dir'): p.add_argument('--'+name,type=Path)
    a=p.parse_args();stage_current(a.carrier,a.dest,a.renderer,a.asar,artifact_pillow_python=a.artifact_pillow_python,artifact_expat_dir=a.artifact_expat_dir)
