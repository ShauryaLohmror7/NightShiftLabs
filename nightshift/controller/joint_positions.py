"""Subscribe to joint positions only while the named A15 job owns the assigned PF400."""
import argparse
import asyncio
import fcntl
import json
import math
import os
import sys
import tempfile
from contextlib import closing
from datetime import datetime, UTC
from pathlib import Path
from uuid import UUID, uuid4

from shared.devices import check_device, current_device_set
from unitelabs.sdk import Client

from nightshift.platform.joint_positions import GROUP, MAX_SAMPLES, advance, read_session, validate_session
from nightshift.platform.teach_points import arm_name
from scripts.run import Api

from .export import _reader, read_run
from .platform import ROOT, OfficialPlatform

ACTIVE = {"RUNNING","PAUSED","AWAITING_INPUT"}
NATIVE = ("Column","Shoulder","Elbow","Wrist","Gripper","Rail")


def now():
    return datetime.now(UTC).isoformat()


def reserved(database, doc):
    with closing(_reader(database)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        identity = db.execute("SELECT identity FROM controller_identity WHERE singleton=1").fetchone()
        rows = list(db.execute("""
            SELECT id,remote,version,experiment,slug,status,checkpoint FROM controller_jobs
            WHERE status != 'completed'
              AND checkpoint NOT IN ('prerequisite_incomplete','released','withdrawn')
              AND NOT (status='queued' AND checkpoint='queued' AND remote IS NULL AND form IS NULL)
        """))
    if not identity or json.loads(identity[0]) != ["platform",doc["team_name"],doc["device_set"]] or len(rows) != 1:
        return False
    row = rows[0]
    return (row[:5] == tuple(doc[k] for k in ("controller_run_id","platform_run_id","plan_version","experiment_id","workflow_slug"))
            and row[5] in {"running","awaiting_operator"} and row[6] in ACTIVE)


def context(root, local, remote):
    if str(UUID(local)) != local or str(UUID(remote)) != remote:
        raise ValueError("Invalid run identity")
    database = root / ".env.controller/db.sqlite3"
    job,team,device_set,receipt,_ = read_run(database,local)
    if job["remote"] != remote:
        raise ValueError("Wrong remote run")
    doc = {"schema_version":"1","source":"platform","kind":"pf400.joint_positions",
           "session_id":str(uuid4()), "controller_run_id":local,"platform_run_id":remote,
           "start_event_id":receipt.event_id,"experiment_id":job["experiment"],"plan_version":job["version"],
           "workflow_slug":job["slug"],"team_name":team,"device_set":device_set}
    if not reserved(database,doc):
        raise ValueError("No matching active confirmed queue reservation")
    return database,doc


class RunStatusReader:
    """Bound each read on the organizer's already authenticated session."""
    def __init__(self, api):
        self.api = api

    def get(self, path):
        response = self.api.session.get(self.api.base+path, timeout=(2,3), allow_redirects=False)
        if response.status_code != 200:
            raise ValueError("Remote status unavailable")
        return response.json()


def active_remote(api, remote):
    # Confirm the authenticated start handle is *still* active after receiving each batch.
    # A terminal or uncertain status discards the unconfirmed tail of the stream.
    item = api.get("/runs/"+remote)
    return item.get("id") == remote and item.get("status") in ACTIVE and bool(item.get("startTime")) and not item.get("endTime")


def write(doc, root):
    directory = root / GROUP
    if directory.resolve() != root.resolve() / GROUP:
        raise ValueError("Invalid telemetry directory")
    directory.mkdir(parents=True,exist_ok=True)
    file = directory / (doc["session_id"]+".json")
    raw = json.dumps(doc, allow_nan=False, separators=(",",":")).encode()
    validate_session(raw, file.name)
    if file.exists():
        advance(read_session(file),doc)
    with tempfile.NamedTemporaryFile(dir=directory,delete=False) as out:
        temporary = Path(out.name)
        try:
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
            os.replace(temporary,file)
        finally:
            temporary.unlink(missing_ok=True)
    return file.relative_to(root)


async def receive(subscription, samples, admitted, seconds, *, max_samples=MAX_SAMPLES):
    loop = asyncio.get_running_loop()
    deadline = loop.time()+seconds
    last_kept = -math.inf
    first = True
    iterator = aiter(subscription)
    while loop.time() < deadline:
        try:
            # SiLA observables may be silent while the value is stationary.
            # Await one read until the acquisition deadline; the UI expires the
            # old sample independently, and the supervisory task checks the run.
            async with asyncio.timeout_at(deadline):
                value = await anext(iterator)
        except StopAsyncIteration:
            return "stream_closed"
        except TimeoutError:
            return "duration_limit" if loop.time() >= deadline else "unavailable"
        stamp, tick = now(), loop.time()
        if first and isinstance(value, dict) and (not value or set(value)=={"id","created","action","source"}):
            first = False
            continue
        first = False
        if not isinstance(value,dict) or set(value) != set(NATIVE) or not all(
                type(value[k]) in (float,int) and math.isfinite(value[k]) for k in NATIVE):
            return "invalid_sample"
        if tick-last_kept < .25:
            continue
        if not admitted():
            return "scope_lost"
        # This clock marks observation in the SDK consumer. No device timestamp is supplied.
        samples.append({"sequence":len(samples)+1,"received_at":stamp,"sensor_at":None,
                        "joints":{key.lower():value[key] for key in NATIVE}})
        last_kept = tick
        if len(samples) >= max_samples:
            return "sample_limit"
    return "duration_limit"


async def observe(doc, database, root, api, seconds):
    if not 1 <= seconds <= 300 or current_device_set() != doc["device_set"]:
        raise ValueError("Invalid observer duration or assignment")
    name = arm_name(doc["device_set"])
    service = check_device(name)
    async with Client() as client:
        async with asyncio.timeout(12):
            matches = [d for d in await client.list_devices(auto=True) if d.name==name and service in (d.server_uuids or ())]
        if len(matches) != 1:
            raise ValueError("Assigned arm identity unavailable")
        doc = {**doc,"device":{"id":matches[0].id,"service_id":service,"display_name":name},
               "stale_after_ms":3000,"status":"observing","samples":[],"started_at":now()}
        doc["updated_at"] = doc["started_at"]
        def admitted(): return reserved(database,doc)
        async def confirmed():
            return admitted() and await asyncio.to_thread(active_remote,api,doc["platform_run_id"]) and admitted()
        if not await confirmed():
            raise ValueError("No confirmed active platform run")
        path = write(doc,root)
        pending = []
        status = "unavailable"
        loop = asyncio.get_running_loop()
        deadline = loop.time() + seconds - (datetime.now(UTC)-datetime.fromisoformat(doc["started_at"])).total_seconds()

        async def collect():
            async with asyncio.timeout(12):
                arm = await client.get_service(service)
                stream = await arm.joint_movement_controller.subscribe_joint_positions_with_rail()
                # Sensor.__call__ enables SDK retries. A transport break ends this observer session.
                stream.retry = False
            async with stream as subscription:
                return await receive(subscription,pending,admitted,max(0,deadline-loop.time()))

        task = asyncio.create_task(collect())
        try:
            async with asyncio.timeout_at(deadline):
                while True:
                    # Waiting for the guard interval must never cancel an outstanding SDK read.
                    done,_ = await asyncio.wait({task},timeout=2)
                    stop = len(pending)
                    if not await confirmed():
                        status = "scope_lost"
                        break
                    if stop > len(doc["samples"]):
                        update = {**doc,"samples":pending[:stop],"updated_at":now()}
                        write(update,root)
                        doc = update
                    if done:
                        status = task.result()
                        break
        except TimeoutError:
            status = "duration_limit" if loop.time() >= deadline else "unavailable"
        except Exception:
            status = "unavailable"
        finally:
            task.cancel()
            finished,_ = await asyncio.wait({task},timeout=2)
            if task in finished and not task.cancelled():
                task.exception()
            elif not finished:
                task.cancel()
            doc.update(status=status, updated_at=now())
            write(doc,root)
        return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("controller_run_id")
    parser.add_argument("platform_run_id")
    parser.add_argument("--seconds",type=int,choices=range(1,301),default=300,metavar="1–300")
    args = parser.parse_args()
    try:
        database,doc = context(ROOT,args.controller_run_id,args.platform_run_id)
        config = json.loads((ROOT/".env.controller/approvals.json").read_bytes())
        if (config["team"],config["device_set"]) != (doc["team_name"],doc["device_set"]):
            raise ValueError("Assignment mismatch")
        os.environ.update(OfficialPlatform(config["team"],config["device_set"])._environment())
        # A separate observer lock never competes with the controller's command reservation.
        with (database.parent/"joint-observer.lock").open("a") as latch:
            fcntl.flock(latch,fcntl.LOCK_EX|fcntl.LOCK_NB)
            print(asyncio.run(observe(doc,database,ROOT,RunStatusReader(Api()),args.seconds)))
        return 0
    except Exception as error:
        print("Assigned joint observer unavailable ("+type(error).__name__+").",file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
