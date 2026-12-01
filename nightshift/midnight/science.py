"""Validate public Midnight Express observations without running workflow code."""
import math
import re
from datetime import datetime, timedelta

SLUG = "w90-midnight-express"
DEMO = "midnight-express"
QC_KINDS = {"midnight.qc.classified", "midnight.qc.withheld"}
REASONS = {"The reader must return exactly A2 and H11.", "Both absorbances must be finite numbers."}


def plan_identifier(value):
    return isinstance(value,str) and re.fullmatch(r"p1-[a-f0-9]{64}-[a-f0-9]{64}",value) is not None


def setup_fields(text):
    from nightshift.contracts import Span
    from nightshift.intake import OperatorInput
    for name,kind in (("barcode","text"),("initial_setup_confirmed","boolean")):
        start=text.index("`"+name+"`")+1
        yield OperatorInput(name,kind,(),"initial setup",Span(start=start,end=start+len(name),quote=name))


def number(x):
    return type(x) in (float, int) and math.isfinite(x)


def require(ok):
    if not ok:
        raise ValueError("Invalid Midnight Express evidence")


def utc(value):
    require(isinstance(value, str))
    t = datetime.fromisoformat(value)
    require(t.utcoffset() == timedelta(0))
    return t


def check_decision(p):
    values = p["readings"]
    require(isinstance(values, dict) and set(values) == {"A2", "H11"} and all(number(v) for v in values.values()))
    accepted = all(v <= 0.005 for v in values.values())
    require(number(p["mean_od"]) and math.isclose(p["mean_od"], values["A2"]/2 + values["H11"]/2, rel_tol=1e-12, abs_tol=1e-12))
    require(p["classification"] == ("ACCEPTED" if accepted else "REVIEW_REQUIRED"))
    require(p["final_station"] == ("OUT_1" if accepted else "OUT_2"))


def qc_observation(record, kind):
    p = record["payload"]
    require(record.get("action_id") == "classify" and record.get("plate_id") == "P1" and record.get("device_id") is None)
    if kind == "midnight.qc.classified":
        check_decision(p)
        require(p["status"] == "classified" and p.get("reason") is None)
    else:
        require(p["status"] == "attention_required" and (p.get("reason") in REASONS or isinstance(p.get("reason"),str) and re.fullmatch(r"Reader acquisition failed \([A-Za-z_][A-Za-z0-9_]{0,60}(?:Error|Exception)\)\.",p["reason"])))
        require(all(p.get(k) is None for k in ("readings", "mean_od", "classification", "final_station")))
    keys = ("status", "readings", "mean_od", "classification", "final_station", "reason")
    return {"kind":kind, "timestamp":record["timestamp"], "action_id":"classify", "plate_id":"P1",
            "payload":{key:p.get(key) for key in keys}}


def check_result(p):
    require(isinstance(p, dict) and set(p) == {"protocol","plate","readings","mean_od","classification","final_station","history","elapsed_seconds"})
    require(p["protocol"] == "Midnight Express" and isinstance(p["plate"],str) and 0<len(p["plate"])<=128 and p["plate"].isprintable())
    check_decision(p)
    require(number(p["elapsed_seconds"]) and p["elapsed_seconds"]>=0)
    require(isinstance(p["history"], list) and len(p["history"])==3)
    path=["IN_1", "BIOSHAKE", "READER", p["final_station"]]
    clocks=[]
    for i, row in enumerate(p["history"]):
        require(isinstance(row, dict) and set(row)=={"from","to","plate","at"} and row["plate"]=="P1")
        require((row["from"],row["to"])==tuple(path[i:i+2]))
        clocks.append(utc(row["at"]))
    require(clocks==sorted(clocks))
