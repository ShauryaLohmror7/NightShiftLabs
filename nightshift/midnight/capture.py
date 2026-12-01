"""Import sanitized Midnight Express evidence only from the designated controller's read-only SQLite snapshot."""
import argparse
import fcntl
import hashlib
import json
import os
import re
from pathlib import Path
from uuid import UUID

from nightshift.contracts import ExecutionEvent
from nightshift.controller import export
from nightshift.controller import _structured as structured
from nightshift.controller._public_fields import SECRET
from nightshift.storage._data import check_content
from .science import DEMO, QC_KINDS, SLUG, check_result, plan_identifier, require, utc

ROOT = Path(__file__).resolve().parents[2]
DIRECTORY = Path("evidence/platform") / DEMO
LIMIT = 8 * 1024 * 1024
DIGEST = re.compile(r"[a-f0-9]{64}")
FIELDS = {"schema_version","source","platform_run_id","demo","workflow_revision","protocol_sha256","workflow_slug",
          "controller_run_id","run_id","experiment_id","plan_version","events","team_name","device_set","start_time",
          "workflow_status","terminal_state","end_time","scientific_verdict","reported_result","original_result_line",
          "result_sequence","timeline","capture_sha256"}
PUBLIC = {"remote_identity", "run_state","operator_answer_accepted","operator_prompt_logged","operator_barcode",
          "reader_measurement","reported_result","action.requested","plate.location.observed","workcell.transfer.uncertain",
          "device.operation.completed","instrument.measurement","workcell.resources.observed","workcell.inventory.confirmed","workcell.inventory.completed"} | structured.OPERATING | QC_KINDS


def digest(doc):
    return hashlib.sha256(json.dumps(doc,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()


def validate_payload(event,p):
    kind=event.kind
    if kind=="remote_identity":
        require(set(p)=={"receipt"})
        return
    if kind=="run_state":
        require(p.keys() <= {"status","start_time","end_time","form"} and p.get("status") in export.OBSERVED)
        for k in ("start_time","end_time"):
            if k in p: utc(p[k])
        if "form" in p:
            form=p["form"]
            require(set(form)=={"form_id","prompt","fields_schema"} and structured.safe_id(form["form_id"]))
            schema=form["fields_schema"]
            require(schema.keys()<={"type","properties","required"} and schema.get("type","object")=="object" and
                    schema["properties"].keys()<={"barcode","initial_setup_confirmed","confirmed","completed"} and
                    set(schema.get("required",[]))<=set(schema["properties"]))
            bounds={"minLength","maxLength","minimum","maximum","exclusiveMinimum","exclusiveMaximum"}
            require(all(x.keys()<={"type","enum","const"}|bounds and all(type(x[k]) in (int,float) for k in x.keys()&bounds)
                        for x in schema["properties"].values()))
        return
    if kind=="operator_answer_accepted":
        require(set(p)=={"form_id","submitted_at","answers"} and structured.safe_id(p["form_id"]))
        utc(p["submitted_at"])
        require(p["answers"].keys()<={"barcode","initial_setup_confirmed","confirmed","completed"} and
                isinstance(p["answers"].get("barcode",""),str) and all(type(v) is bool for k,v in p["answers"].items() if k!="barcode"))
        return
    require(structured.safe_id(p.get("log_id")))
    if "logged_at" in p: utc(p["logged_at"])
    content={k:v for k,v in p.items() if k not in ("log_id","logged_at")}
    if kind=="reported_result":
        require(set(content)=={"result","original_line"})
        return
    if kind=="operator_prompt_logged":
        require(set(content)=={"prompt"} and content["prompt"].startswith(export.PROMPT))
        return
    if kind=="operator_barcode":
        require(set(content)=={"barcode"} and isinstance(content["barcode"],str))
        return
    if kind=="reader_measurement":
        require(content==export.reader_values(content))
        return
    emitted=content.pop("emitted_kind",kind)
    clock=content.pop("emitted_at",event.timestamp.isoformat())
    if emitted!=kind:
        require((kind,emitted) in (("plate.location.observed","workcell.transfer.completed"),("action.requested","workcell.transfer.started")))
    public=structured.observation({**event.model_dump(mode="json"),"kind":emitted,"timestamp":clock,"payload":content},"sim-1",SLUG)
    require(public and public["payload"]==content)


def validate(doc, remote):
    require(set(doc)==FIELDS and str(UUID(remote))==remote and doc["platform_run_id"]==remote)
    require(doc["capture_sha256"]==digest({k:v for k,v in doc.items() if k!="capture_sha256"}))
    require((doc["schema_version"],doc["demo"],doc["workflow_slug"],doc["source"],doc["team_name"],doc["device_set"])
            ==("1",DEMO,SLUG,"platform","team-pipette","sim-1"))
    require(doc["run_id"]==doc["controller_run_id"] and all(structured.safe_id(doc[k]) for k in ("run_id","experiment_id"))
            and (structured.safe_id(doc["plan_version"]) or plan_identifier(doc["plan_version"])))
    require(all(DIGEST.fullmatch(doc[k]) for k in ("workflow_revision","protocol_sha256")))
    check_content(doc)
    require(not SECRET.search(json.dumps(doc)))
    state,terminal=doc["workflow_status"],doc["terminal_state"]
    require(state in export.OBSERVED and terminal==(state if state in export.TERMINAL else None))
    start=utc(doc["start_time"]) if doc["start_time"] else None
    end=utc(doc["end_time"]) if doc["end_time"] else None
    require(not end or start and start<=end)
    require(doc["scientific_verdict"]=="unverified")
    rows,events=doc["timeline"],doc["events"]
    require(isinstance(rows,list) and isinstance(events,list) and 1<=len(rows)==len(events)<=10000)
    used=set()
    last=0
    findings=[]
    statuses=[]
    for i,(row,raw) in enumerate(zip(rows,events,strict=True),1):
        event=ExecutionEvent.model_validate_json(json.dumps(raw))
        require(event.run_id==doc["run_id"] and event.plan_version==doc["plan_version"] and event.source=="platform" and
                event.sequence==i and event.event_id not in used and event.kind in PUBLIC)
        used.add(event.event_id)
        require(type(row["sequence"]) is int and last<row["sequence"]==event.payload["controller_sequence"] and row["kind"]==event.kind)
        last=row["sequence"]
        utc(row["observed_at"])
        p={k:v for k,v in event.payload.items() if k!="controller_sequence"}
        validate_payload(event,p)
        keys={"kind","sequence","observed_at"} | set(p)
        for key in ("action_id","device_id","plate_id"):
            if getattr(event,key):
                require(row.get(key)==getattr(event,key))
                keys.add(key)
        if "timestamp" in row:
            require(utc(row["timestamp"])==event.timestamp)
            keys.add("timestamp")
        require(set(row)==keys and all(row[k]==v for k,v in p.items()))
        if i==1:
            require(event.kind=="remote_identity" and set(p)=={"receipt"} and p["receipt"] in ("started","attached"))
        elif event.kind=="remote_identity":
            raise ValueError("Multiple run identities")
        if event.kind=="run_state":
            require(p.get("status") in export.OBSERVED)
            statuses.append(p)
        if event.kind=="reported_result":
            check_result(p["result"])
            require(structured.safe_id(p.get("log_id")) and export._original_line(p["original_line"],p["result"]) is not None)
            findings.append(row)
    require(statuses and statuses[-1]["status"]==state)
    if start: require(any("start_time" in x and utc(x["start_time"])==start for x in statuses))
    if end: require(any("end_time" in x and utc(x["end_time"])==end for x in statuses))
    require(len(findings)<=1)
    if findings:
        r=findings[0]
        require((doc["result_sequence"],doc["reported_result"],doc["original_result_line"])==(r["sequence"],r["result"],r["original_line"]))
    else:
        require(all(doc[k] is None for k in ("result_sequence","reported_result","original_result_line")))
    # The original RESULT is a summary. Conflicting instrument or placement receipts cannot support it.
    if findings:
        result=findings[0]["result"]
        for row in rows:
            if row["kind"]=="instrument.measurement":
                require(row["wavelength_nm"]==492 and row["readings"]==result["readings"])
            elif row["kind"] in QC_KINDS:
                require(row["kind"]=="midnight.qc.classified" and all(row[k]==result[k] for k in ("readings","mean_od","classification","final_station")))
            elif row["kind"]=="plate.location.observed" and row.get("emitted_kind")=="workcell.transfer.completed":
                receipt=row.get("receipt")
                require(receipt and any((x["plate"],x["from"],x["to"],utc(x["at"]))==
                        (receipt["plate"],receipt["from"],receipt["to"],utc(receipt["at"])) for x in result["history"]))
            elif row["kind"]=="workcell.inventory.completed" and row.get("action_id")=="cleanup":
                require(row["plate_locations"].get("P1")==result["final_station"])
    return doc


def read(path):
    require(path.is_file() and all(not p.is_symlink() for p in (path,*path.parents[:3])) and path.stat().st_size<=LIMIT)
    data=path.read_bytes()
    require(len(data)<=LIMIT)
    return validate(json.loads(data),path.stem)


def advance(old,new):
    require(all(old[k]==new[k] for k in ("platform_run_id","controller_run_id","experiment_id","plan_version","workflow_revision","protocol_sha256")))
    for k in ("events","timeline"):
        require(len(new[k])>=len(old[k]) and all(export._includes(a,b) for a,b in zip(new[k],old[k])))
    for k in ("start_time","end_time","terminal_state","reported_result","result_sequence","original_result_line"):
        require(old[k] is None or old[k]==new[k])


def import_run(database, job, root=ROOT):
    from .plan import protocol_digest
    obj=export.build_export(database,job,root,midnight=True)
    obj["protocol_sha256"]=hashlib.sha256((root/SLUG/"protocol.md").read_text().encode()).hexdigest()
    require(obj["protocol_sha256"]==protocol_digest())
    obj["capture_sha256"]=digest(obj)
    validate(obj,obj["platform_run_id"])
    data=(json.dumps(obj,indent=2,ensure_ascii=False,allow_nan=False)+"\n").encode()
    require(len(data)<=LIMIT)
    directory=(root/DIRECTORY)
    require(directory.resolve()==directory)
    directory.mkdir(parents=True,exist_ok=True)
    path=directory/(obj["platform_run_id"]+".json")
    fd=os.open(directory,os.O_RDONLY)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX)
        if path.exists(): advance(read(path),obj)
        export._publish(directory,path,data)
    finally:
        os.close(fd)
    return path


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database",required=True,type=Path)
    parser.add_argument("--run",required=True)
    args=parser.parse_args()
    print(import_run(args.database,args.run))


if __name__=="__main__":
    main()
