"""Stage C from a verified 0.9.20 carrier. Never retarget the shortcut or overwrite a version."""
from pathlib import Path
import sys,os,json,shutil,argparse
from stage_campus_shared import stage,RELEASE,SOURCE,digest,regular,assert_model_free
sys.path.insert(0,str(SOURCE/'scripts/knowledge'))
from build_contextual_release import compile_c
PATCH=('backend/knowledge/regulations/contextual.py','backend/knowledge/regulations/index_store.py',
       'backend/knowledge/regulations/desktop_turn.py','backend/knowledge/regulations/dashscope_sai.py')
def build(asar,scratch):
    base='0.9.20';version='0.9.21'; dest=RELEASE/version
    if dest.exists() or scratch.resolve()!=scratch or not scratch.is_relative_to(Path(r'D:\guet-build-scratch')) or scratch.exists():raise ValueError('fresh D staging directory required')
    scratch.mkdir()
    root=SOURCE/'guet数据文件/规章制度-C1'
    h=compile_c(root,scratch/'assets',root/'approved-embeddings.npy',SOURCE/'model/embedding_m3')
    from knowledge.regulations.dashscope_sai import APPROVED_SNAPSHOT
    if h!=APPROVED_SNAPSHOT:raise ValueError('public evidence digest mismatch')
    stage(asar.resolve(strict=True),base,version,destination_root=scratch)
    top=scratch/version/'Campus-RAG-Windows';service=top/'runtime/service';assets=top/'runtime/regulations'
    for name in PATCH:shutil.copy2(regular(SOURCE/name),service/name)
    meta=json.loads((top/'BUILD-INFO.json').read_text('utf8'))
    for n in ('regulations.snapshot','regulations.vectors.bin'):
        shutil.copy2(regular(scratch/'assets'/n),assets/n)
        if digest(assets/n)!=digest(scratch/'assets'/n):raise ValueError('copy failed')
    meta['regulations_snapshot_sha256']=h
    vh=digest(assets/'regulations.vectors.bin')
    for k in list(meta):
        if 'vector' in k and k.endswith('sha256'):meta[k]=vh
    meta.update(regulations_vectors_sha256=vh,regulations_scheme='full-section-context-C1',
                complete_sections=794,public_documents=28,unresolved_source_notes=8)
    meta['patch_sha256'].update({n:digest(service/n) for n in PATCH})
    for n in (top/'BUILD-INFO.json',top/'win-unpacked/resources/BUILD-INFO.json'):n.write_text(json.dumps(meta,indent=2)+'\n',encoding='utf8')
    assert_model_free(top)
    if dest.exists():raise ValueError('target occupied')
    (scratch/version).rename(dest)
    print('STAGED ONLY',dest)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--asar',required=True,type=Path);p.add_argument('--scratch',required=True,type=Path)
    a=p.parse_args();build(a.asar,a.scratch)
