"""Offline-only pressure test over immutable public evidence. Emits timings to stdout."""
import concurrent.futures, json, runpy, statistics, sys, time
from pathlib import Path
old_argv=sys.argv[:]
try:
    sys.argv=['verify_public_edd_ranking.py','--ids','__init_only__']
    env=runpy.run_path(str(Path(__file__).with_name('verify_public_edd_ranking.py')))
finally:
    sys.argv=old_argv
questions={a[0]:a[1] for a in env['jobs']}
dt,ctx=env['dt'],env['ctx']
def run(k):
    ctx.d={};t=time.perf_counter()
    try:
        result=dt.PublicReply.lookup(questions[k]).evidence
        return [k,round(time.perf_counter()-t,4),result['regulations_status'],len(result.get('regulation_cards',[])),ctx.d]
    except Exception as exc:
        return [k,round(time.perf_counter()-t,4),type(exc).__name__,0,ctx.d]
def group(ids):
    t=time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(ids)) as pool:
        rows=list(pool.map(run,ids))
    print('LOAD',len(ids),round(time.perf_counter()-t,4),json.dumps(rows,ensure_ascii=False),flush=True)
    return rows
if __name__=='__main__':
    # Distinct questions at each width preceding one exact-input warm replay. No private input.
    cold=run('R18A');print('COLD',cold,flush=True)
    assert cold[2]=='ok'
    cases=[['F2A'],['F2B','M4A'],['F5A','V1','R30A','D3'],['F5B','R18B','M4B','V2','D2','D4','R27A','R27B']]
    samples=[]
    for ids in [*cases,cases[-1]]:
        rows=group(ids);samples+=rows
    assert all(r[2]=='ok' and r[3]==3 for r in samples)
