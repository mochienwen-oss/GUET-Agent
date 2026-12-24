"""Explicit offline sources and smoke gate for Windows artifact dependencies.

No package installer or network is used. A complete carrier needs no override;
otherwise a caller must provide both canonical sources and the Pillow
interpreter must match the carrier ABI/version. Only a fresh staged runtime is
written. The smoke process has no developer PATH/PYTHONPATH to hide missing DLLs.
"""
from pathlib import Path
import os
import json
import re
import subprocess
import shutil
from stage_campus_shared import regular, copied_tree, digest

FINGERPRINT = 'import sys,struct,platform,json; print(json.dumps([sys.version,sys.implementation.cache_tag,struct.calcsize("P"),platform.python_compiler()]))'
PIL_DLLS = ('deflate.dll','freetype.dll','glib-2.0-0.dll','graphite2.dll','harfbuzz.dll',
            'iconv.dll','intl-8.dll','lcms2.dll','Lerc.dll','libbz2.dll','libjpeg.dll',
            'liblzma.dll','libpng16.dll','libtiff.dll','libwebp.dll','libwebpdecoder.dll',
            'libwebpdemux.dll','libwebpmux.dll','libzstd.dll','openjp2.dll','tiff.dll',
            'zlib.dll','zstd.dll')
EXPAT_DLLS = ('expat.dll','libexpat.dll')
SMOKE = r'''
import io,json,sys
from pathlib import Path
from importlib.metadata import version
import pyexpat
from PIL import Image
from openpyxl import Workbook,load_workbook
from docx import Document
root=Path(sys.executable).parent.resolve()
for mod in ('PIL','openpyxl','docx'):
    module=sys.modules[mod]
    assert Path(module.__file__).resolve().is_relative_to(root), (mod,module.__file__)
assert int(version('Pillow').split('.')[0])>=11
png=io.BytesIO(); Image.new('RGB',(16,16),'white').save(png,format='PNG'); png.seek(0)
assert Image.open(png).size==(16,16)
x=Workbook(); x.active.append(['key','value']); x.active.append(['a',17]); xb=io.BytesIO(); x.save(xb)
assert list(load_workbook(io.BytesIO(xb.getvalue())).active.values)==[('key','value'),('a',17)]
d=Document(); d.add_paragraph('Word check'); db=io.BytesIO(); d.save(db); assert Document(io.BytesIO(db.getvalue())).paragraphs[0].text=='Word check'
print(json.dumps({'expat':pyexpat.EXPAT_VERSION,'pillow':version('Pillow'),'xlsx':version('openpyxl'),'docx':version('python-docx'),'verified':'png/xlsx/docx round trips'}))
'''


def _canonical(path):
    if path.resolve(strict=True)!=path: raise ValueError('canonical artifact dependency path required')
    return regular(path)


def _run(python,code):
    # Remove paths that could silently supply dependencies from another environment.
    env={k:v for k,v in os.environ.items() if not k.upper().startswith(('PYTHON','CONDA'))}
    system=Path(os.environ['SystemRoot'])
    env['PATH']=os.pathsep.join((str(python.parent),str(system/'System32'),str(system)))
    env['PYTHONNOUSERSITE']='1'
    cp=subprocess.run([str(python),'-I','-B','-X','utf8','-c',code],cwd=python.parent,env=env,check=True,
                      text=True,encoding='utf-8',errors='replace',capture_output=True,timeout=120)
    return json.loads(cp.stdout)


def _dist(site,name,pattern):
    candidates=list(site.glob(pattern))
    if len(candidates)!=1: raise ValueError('expected exactly one '+name+' dist-info')
    return _canonical(candidates[0])


def prepare_artifact_dependencies(carrier_python, pillow_python=None,expat_dir=None):
    supplied=(pillow_python,expat_dir)
    if not any(supplied):
        # Fail before copying the full carrier if it already lacks dependencies.
        smoke_artifacts(carrier_python)
        return None
    if not all(supplied): raise ValueError('specify both artifact dependency sources or none')
    pillow_python,expat_dir=map(_canonical,supplied)
    if _run(carrier_python,FINGERPRINT)!=_run(pillow_python,FINGERPRINT):
        raise ValueError('Pillow source interpreter does not exactly match carrier Python')
    pillow_site=_canonical(pillow_python.parent/'Lib/site-packages')
    pillow_dist=_dist(pillow_site,'Pillow','pillow-*.dist-info')
    wheel=(pillow_dist/'WHEEL').read_text(encoding='utf-8')
    abi=_run(carrier_python,FINGERPRINT)[1].replace('cpython-','cp')
    if f'Tag: {abi}-{abi}-win_amd64' not in wheel or not re.search(r'\bpillow-(?:1[1-9]|[2-9][0-9])\.',pillow_dist.name):
        raise ValueError('Pillow wheel is missing matching Windows ABI/version')
    packages=[_canonical(pillow_site/'PIL'),pillow_dist]
    if not (packages[0]/'Image.py').is_file() or not list(packages[0].glob(f'_imaging.{abi}-win_amd64.pyd')):
        raise ValueError('incomplete Pillow source')
    dll_root=_canonical(pillow_python.parent/'Library/bin')
    dlls=[_canonical(expat_dir/name) for name in EXPAT_DLLS]
    dlls.extend(_canonical(dll_root/name) for name in PIL_DLLS if (dll_root/name).is_file())
    return packages,dlls


def dependency_exclusions(rel,names):
    if rel==Path('python/Lib/site-packages'):
        return {name for name in names if name=='PIL' or name.lower().startswith('pillow-') and name.endswith('.dist-info')}
    return set()


def install_artifact_dependencies(staged_python,plan):
    if plan is not None:
        packages,dlls=plan
        dest_site=staged_python.parent/'Lib/site-packages'
        for src in packages:
            copied_tree(src,dest_site/src.name,lambda rel,names: ())
        for src in dlls:
            dst=staged_python.parent/src.name
            # Expat must come from the explicit matching build; preserve carrier DLLs
            # used by existing dependencies otherwise. The round-trip gate detects ABI failure.
            if not dst.exists() or src.name in EXPAT_DLLS:
                shutil.copy2(src,dst)
        print('Explicit artifact dependencies copied to fresh stage',flush=True)
    return smoke_artifacts(staged_python)


def smoke_artifacts(python):
    try: return _run(python,SMOKE)
    except subprocess.CalledProcessError as exc:
        raise ValueError('Artifact runtime smoke failed: '+(exc.stderr or 'dependency probe exited unsuccessfully')[-500:]) from exc
