"""Inert SQLite fixture exclusively in tmp_path. These are never published as platform evidence."""
import json
import sqlite3
from datetime import datetime
from types import SimpleNamespace
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nightshift.controller import platform
from nightshift.controller._structured import observation
from nightshift.midnight import capture,lookup,plan
from nightshift.midnight.science import SLUG
from nightshift.contracts import ExecutionEvent

REMOTE=str(UUID(int=947))
JOB="test-job"
ORIGINAL="test-original"
VERSION="fixture-reviewed-plan"
REV="a"*64
AT="2026-12-01T10:22:30Z"


@pytest.fixture
def evidence(tmp_path,monkeypatch):
    root=tmp_path.resolve()
    source=root/SLUG
    source.mkdir()
    (source/"protocol.md").write_text(plan.protocol_text())
    monkeypatch.setattr(platform,"reviewed_revision",lambda root,slug:REV)
    monkeypatch.setattr(lookup,"reviewed_revision",lambda root,slug:REV)
    versions={id:plan.build_plan(plan.extract_spec(id,plan.protocol_text())) for id in (ORIGINAL,"another-copy")}
    dbfile=root/"fixture.sqlite"
    with sqlite3.connect(dbfile) as db:
        db.executescript("""CREATE TABLE controller_identity(singleton INTEGER,identity TEXT);
            CREATE TABLE controller_jobs(id TEXT,version TEXT,slug TEXT,remote TEXT,status TEXT,experiment TEXT,revision TEXT);
            CREATE TABLE controller_events(run TEXT,seq INTEGER,body TEXT);""")
        db.execute("INSERT INTO controller_identity VALUES(1,?)",(json.dumps(["platform","team-pipette","sim-1"]),))
        db.execute("INSERT INTO controller_jobs VALUES(?,?,?,?,?,?,?)",(JOB,versions[ORIGINAL].plan_version,SLUG,REMOTE,"completed",ORIGINAL,REV))
        def record(kind,p,**ids):
            n=db.execute("SELECT COUNT(*) FROM controller_events").fetchone()[0]+1
            event=ExecutionEvent(event_id=f"fixture-{n}",run_id=JOB,sequence=n,source="platform",kind=kind,timestamp=datetime.fromisoformat(AT),
                                 plan_version=versions[ORIGINAL].plan_version,payload=p,**ids)
            db.execute("INSERT INTO controller_events VALUES(?,?,?)",(JOB,n,event.model_dump_json()))
        decision={"status":"classified","readings":{"A2":.001,"H11":.003},"mean_od":.002,"classification":"ACCEPTED","final_station":"OUT_1","reason":None}
        result={**{k:v for k,v in decision.items() if k not in ("status","reason")},"protocol":"Midnight Express","plate":"fixture-barcode","elapsed_seconds":12,
                "history":[{"plate":"P1","from":a,"to":b,"at":AT} for a,b in (("IN_1","BIOSHAKE"),("BIOSHAKE","READER"),("READER","OUT_1"))]}
        record("started",{"platform_run_id":REMOTE})
        record("AWAITING_INPUT",{"start_time":AT, "pending_form":{"form_id":"fixture-form","prompt":"Confirm setup","fields_schema":{
            "type":"object","properties":{"barcode":{"type":"string","minLength":1},"initial_setup_confirmed":{"type":"boolean"}},
            "required":["barcode","initial_setup_confirmed"]}}})
        record("resume_intent",{"form_id":"fixture-form","answers":{"barcode":"fixture-barcode","initial_setup_confirmed":True}})
        record("resumed",{"form_id":"fixture-form"})
        record("RUNNING",{"start_time":AT})
        record("workcell.inventory.confirmed",{"log_id":"setup","plate_locations":{"P1":"IN_1"},"barcode":"fixture-barcode"},action_id="setup",plate_id="P1")
        record("instrument.measurement",{"log_id":"acquired","wavelength_nm":492,"read_started_at":AT,"readings":decision["readings"]},
               device_id="Infinite 200 Pro - Sim 1")
        record("midnight.qc.classified",{**decision,"log_id":"classify-log"},action_id="classify",plate_id="P1")
        for i,row in enumerate(result["history"],1):
            record("workcell.transfer.completed",{**row,"mover":"robot","at":AT,"receipt":row,
                   "plate_locations":{"P1":row["to"]},"log_id":f"transfer-{i}"},device_id="PF400 750 mm, extended reach, on rail - Sim 1",action_id=f"transfer-{i}",plate_id="P1")
        record("workcell.inventory.completed",{"log_id":"cleanup-log","plate_locations":{"P1":"OUT_1"},
               "resources":{"robot.pose":"SAFE_OUT_1","reader.carrier":"retracted","bioshake.clamp":"released","bioshake.idle":True}},
               action_id="cleanup",plate_id="P1")
        record("reported_result",{"result":result,"message":"RESULT "+json.dumps(result),"log_id":"result-log"})
        record("COMPLETED",{"start_time":AT,"end_time":AT})
    store=SimpleNamespace(get_experiment=lambda i:{"protocol_text":plan.protocol_text() if i in versions else "Different."},
                          list_versions=lambda i:[versions[i]] if i in versions else [])
    return root,dbfile,store,versions


def test_import_and_cross_reference_only_the_exact_reviewed_workflow(evidence):
    root,db,store,versions=evidence
    path=capture.import_run(db,JOB,root)
    assert capture.import_run(db,JOB,root)==path
    assert path.parent==root/"evidence/platform/midnight-express"
    doc=capture.read(path)
    assert len(doc["events"])==13
    assert next(r for r in doc["timeline"] if r["kind"]=="operator_answer_accepted")["answers"]=={"barcode":"fixture-barcode","initial_setup_confirmed":True}
    assert next(r for r in doc["timeline"] if r["kind"]=="workcell.inventory.completed")["resources"]["robot.pose"]=="SAFE_OUT_1"
    assert doc["reported_result"]["plate"]=="fixture-barcode" and "level" not in doc
    assert [r["kind"] for r in doc["timeline"]].count("plate.location.observed")==3
    assert lookup.lookup(root,store,ORIGINAL)["match"]=="original"
    copied=lookup.lookup(root,store,"another-copy")
    assert copied["match"]=="protocol" and copied["capture"]["experiment_id"]==ORIGINAL
    assert copied["selected_plan_version"]==versions["another-copy"].plan_version
    assert lookup.lookup(root,store,"different")["capture"] is None
    assert lookup.lookup(root,store,ORIGINAL,"another-version")["capture"] is None
    assert lookup.lookup(root,store,ORIGINAL,capture=str(UUID(int=101)))["capture"] is None
    app=FastAPI()
    app.include_router(lookup.router(root,lambda:store))
    http=TestClient(app)
    assert http.get("/api/demos/midnight-express/captures",params={"experiment":"another-copy"}).json()["capture"]["platform_run_id"]==REMOTE
    assert http.post("/api/demos/midnight-express/captures").status_code==405


@pytest.mark.parametrize("damage",["source","digest","sequence","private","decision","controller","result_line","no_identity"])
def test_corrupt_captures_fail_closed(evidence,damage):
    root,db,_,_=evidence
    doc=json.loads(capture.import_run(db,JOB,root).read_text())
    inventory=next(i for i,e in enumerate(doc["events"]) if e["kind"]=="workcell.inventory.confirmed")
    classified=next(i for i,e in enumerate(doc["events"]) if e["kind"]=="midnight.qc.classified")
    if damage=="source": doc["source"]="local_mock"
    elif damage=="sequence": doc["events"][2]["payload"]["controller_sequence"]=900
    elif damage=="private":
        doc["events"][inventory]["payload"]["private_note"]="withheld"
        doc["timeline"][inventory]["private_note"]="withheld"
    elif damage=="decision":
        doc["events"][classified]["payload"]["mean_od"]=9
        doc["timeline"][classified]["mean_od"]=9
    elif damage=="controller": doc["events"][2]["run_id"]="other"
    elif damage=="result_line": doc["original_result_line"]="RESULT {}"
    elif damage=="no_identity": doc["events"],doc["timeline"]=doc["events"][1:],doc["timeline"][1:]
    doc["capture_sha256"]="0"*64 if damage=="digest" else capture.digest({k:v for k,v in doc.items() if k!="capture_sha256"})
    with pytest.raises((ValueError,TypeError)): capture.validate(doc,REMOTE)


def test_wrong_assigned_revision_or_authenticated_start_cannot_export(evidence):
    root,db,_,_=evidence
    with sqlite3.connect(db) as con: con.execute("UPDATE controller_jobs SET revision=?",("b"*64,))
    with pytest.raises(ValueError): capture.import_run(db,JOB,root)
    with sqlite3.connect(db) as con:
        con.execute("UPDATE controller_jobs SET revision=?",(REV,))
        con.execute("DELETE FROM controller_events WHERE seq=1")
    with pytest.raises(ValueError): capture.import_run(db,JOB,root)


def test_withheld_acquisition_and_foreign_qc_are_distinct():
    raw={"kind":"midnight.qc.withheld","timestamp":AT,"action_id":"classify","plate_id":"P1","payload":{"status":"attention_required",
         "reason":"Reader acquisition failed (RuntimeError).","readings":None,"mean_od":None,"classification":None,"final_station":None}}
    assert observation(raw,"sim-1",SLUG)
    assert observation(raw,"sim-1","w07-kinetic-read") is None
    assert observation({**raw,"device_id":"foreign"},"sim-1",SLUG) is None
