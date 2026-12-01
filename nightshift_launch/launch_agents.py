#!/usr/bin/env python3
"""One-wave Codex launcher. No auto-merge, no auto-push, no sandbox bypass."""
import argparse
import concurrent.futures
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time


def git(root, *args):
    return subprocess.check_output(['git', *args], cwd=root, text=True, stderr=subprocess.STDOUT).strip()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('side', choices=['A','B'])
    ap.add_argument('--base', default='HEAD', help='Committed common foundation ref')
    ap.add_argument('--max-workers', type=int, default=5)
    ap.add_argument('--ids', nargs='+', help='Subset of workers, e.g. A02 A03 A15')
    ap.add_argument('--timeout-min', type=int, default=45, help='Per-worker limit, not a completion estimate')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--reuse', action='store_true', help='Continue existing worktree without resetting it')
    ap.add_argument('--model', help='Optional installed Codex model override')
    args = ap.parse_args()
    if not 1 <= args.max_workers <= 14 or args.timeout_min < 1:
        ap.error('max-workers must be 1..14 and timeout-min positive')
    ids = args.ids or [f'{args.side}{i:02}' for i in range(2,16)]
    if len(set(ids)) != len(ids) or any(x not in [f'{args.side}{i:02}' for i in range(2,16)] for x in ids):
        ap.error('IDs must be unique workers on this laptop (02–15), not coordinator')
    root = Path(git(Path.cwd(), 'rev-parse', '--show-toplevel'))
    kit = Path(__file__).resolve().parent
    base = git(root, 'rev-parse', '--verify', f'{args.base}^{{commit}}')
    outer = root.parent / f'{root.name}-nightshift-workers'
    logs = outer / 'logs'
    print(f'Foundation: {base}\nWorktree/log directory: {outer}\nWorkers: {", ".join(ids)}; max parallel: {args.max_workers}', flush=True)
    # The common contract must already be in the committed base, not only in a local dirty tree.
    for needed in ('.brain/CONTRACTS.md','.brain/TASKS.md','nightshift_launch/NIGHTSHIFT_CONTEXT.md'):
        try: git(root,'cat-file','-e',f'{base}:{needed}')
        except subprocess.CalledProcessError: ap.error(f'{needed} missing from committed foundation; run coordinator first')
    for ident in ids:
        if not (kit/'agent-prompts'/f'{ident}.md').is_file(): ap.error(f'Missing prompt {ident}')
    if args.dry_run:
        for ident in ids: print(f'{ident}: {outer/ident} -> nightshift/{ident}')
        return 0
    codex = shutil.which('codex')
    if not codex: ap.error('Codex CLI not found; install and authenticate first')
    # Explicitly ensure unique worktrees; prepare sequentially to avoid git lock contention.
    outer.mkdir(exist_ok=True); logs.mkdir(exist_ok=True)
    for ident in ids:
        wt=outer/ident; branch=f'nightshift/{ident}'
        if wt.exists():
            if not args.reuse: ap.error(f'{wt} exists; use --reuse only after confirming previous worker stopped')
            if git(wt,'branch','--show-current') != branch: ap.error(f'Unexpected branch in {wt}')
        else:
            if subprocess.run(['git','show-ref','--verify','--quiet',f'refs/heads/{branch}'],cwd=root).returncode == 0:
                ap.error(f'Branch {branch} already exists without expected worktree; inspect git worktree list')
            git(root,'worktree','add','-b',branch,str(wt),base)
    def run(ident):
        wt=outer/ident
        # Keep platform connection credentials out of ordinary development processes.
        env=os.environ.copy()
        for key in ('BASE_URL','AUTH_URL','CLIENT_ID','CLIENT_SECRET','TEAM_NAME','DEVICE_SET'):
            env.pop(key,None)
        env['NIGHTSHIFT_AGENT_ID']=ident
        prompt=(kit/'agent-prompts'/f'{ident}.md').read_text()
        prompt += f'\n\nYour branch is nightshift/{ident}. Read the committed foundation and any lead handoffs. Do not start nested worker swarms. Work in your own paths, run tests, report scoped changes.\n'
        stamp=time.strftime('%Y%m%d-%H%M%S'); logfile=logs/f'{ident}-{stamp}.log'
        cmd=[codex,'exec','--sandbox','workspace-write']
        if args.model: cmd += ['--model',args.model]
        cmd += ['-']
        print(f'START {ident}: {logfile}',flush=True)
        start=time.time(); rc=1
        try:
            with logfile.open('w') as log:
                proc=subprocess.Popen(cmd,cwd=wt,env=env,stdin=subprocess.PIPE,stdout=log,stderr=subprocess.STDOUT,text=True,start_new_session=True)
                try:
                    proc.communicate(prompt,timeout=args.timeout_min*60); rc=proc.returncode
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid,signal.SIGTERM)
                    try: proc.wait(timeout=10)
                    except subprocess.TimeoutExpired: os.killpg(proc.pid,signal.SIGKILL); proc.wait()
                    rc=124
        except Exception as e:
            print(f'ERROR {ident}: {e}',flush=True)
        status={'agent':ident,'branch':f'nightshift/{ident}','exit_code':rc,'elapsed_seconds':round(time.time()-start),'log':str(logfile),'worktree':str(wt),'note':'Process exit is not test success; coordinator must inspect diff/tests.'}
        (logs/f'{ident}-status.json').write_text(json.dumps(status,indent=2))
        print(f'END {ident}: exit={rc} (review needed)',flush=True)
        return rc
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.max_workers) as pool:
        results=list(pool.map(run,ids))
    return int(any(results))

if __name__=='__main__':
    sys.exit(main())
