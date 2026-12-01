"""Read-only, experiment-scoped lookup for the off-benchmark Midnight Express showcase."""
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from nightshift.controller.platform import reviewed_revision
from nightshift.platform.feed import snapshot_root
from nightshift.platform.levels import _status
from . import plan
from .capture import DIRECTORY, LIMIT, read
from .science import DEMO, SLUG


def lookup(root,store,experiment,version=None,capture=None):
    submitted=store.get_experiment(experiment)
    versions=store.list_versions(experiment)
    selected=next((v for v in reversed(versions) if version is None or v.plan_version==version),None)
    fingerprint=plan.protocol_digest()
    base={"demo":DEMO,"experiment_id":experiment,"selected_plan_version":selected.plan_version if selected else None,
          "protocol_sha256":fingerprint,"workflow_revision":None,"match":None,"captures":[],"capture":None}
    if not plan.matches_protocol(submitted["protocol_text"]) or not selected:
        return {**base,"reason":"Select the reviewed revision of the Midnight Express protocol."}
    expected=plan.build_plan(plan.extract_spec(experiment,submitted["protocol_text"]))
    if selected!=expected:
        return {**base,"reason":"The selected plan differs from the reviewed Midnight Express revision."}
    revision=reviewed_revision(root,SLUG)
    base["workflow_revision"]=revision
    roots={root.resolve(),snapshot_root(root).resolve()}
    found={}
    total=0
    for basis in roots:
        directory=basis/DIRECTORY
        if not directory.exists(): continue
        if directory.resolve()!=directory: raise ValueError("Invalid capture directory")
        paths=list(directory.glob("*.json"))
        if len(paths)>32: raise ValueError("Excessive custom capture count")
        for path in paths:
            total+=path.stat().st_size
            if total>LIMIT*8: raise ValueError("Excessive custom capture size")
            record=read(path)
            if record["protocol_sha256"]!=fingerprint or record["workflow_revision"]!=revision: continue
            if record["experiment_id"]==experiment and record["plan_version"]!=selected.plan_version: continue
            prior=found.get(path.stem)
            if prior and prior!=record:
                from .capture import advance
                old,new=sorted((prior,record),key=lambda d:(len(d["events"]),d["end_time"] is not None))
                advance(old,new)
                record=new
            found[path.stem]=record
    records=sorted(found.values(),key=lambda d:(d["experiment_id"]==experiment,d["start_time"] or "",d["platform_run_id"]),reverse=True)
    public=("platform_run_id","experiment_id","plan_version","workflow_status","start_time","end_time")
    base["captures"]=[{k:rec[k] for k in public} for rec in records]
    record=next((r for r in records if capture is None or r["platform_run_id"]==capture),None)
    if not record: return {**base,"reason":"No matching authenticated platform capture has been imported."}
    return {**base,"match":"original" if record["experiment_id"]==experiment else "protocol","reason":None,
            "capture":{**record,"status":_status(record["workflow_status"]),"verification":record["scientific_verdict"]}}


def router(root:Path,store):
    routes=APIRouter(tags=["Midnight Express evidence"])
    @routes.get("/api/demos/midnight-express/captures")
    def captures(experiment:str=Query(min_length=1,max_length=200),version:str|None=Query(default=None,max_length=200),capture:UUID|None=None):
        try:
            return lookup(root,store(),experiment,version,str(capture) if capture else None)
        except (ValueError,TypeError,KeyError,OSError,RecursionError) as err:
            raise HTTPException(503,"Midnight Express evidence could not be validated.") from err
    return routes
