"""Offline Level 7 candidate and measured profile. All proposed times are local estimates."""

from collections import defaultdict
from datetime import datetime
import hashlib
import json
from random import Random
from pathlib import Path
from statistics import median

H, V, S, R, A = "hettich", "vspin", "stx", "reader", "robot"
PORT, STAGE, READER = "STX_TRANSFER", "VSPIN_LOADER", "READER"
WARM = "prewarm and observe temperature"
HSPIN, VSPIN = "configure and spin to standstill", "spin balanced buckets"
OPEN, CLOSE = "expose rotor position", "close rotor door"
EXT, RET, READ = "extend carrier", "retract carrier", "read absorbance"
ARM = "transfer plate"
UNSTORE, STORE = "unload incubator slot", "load incubator slot"
LOAD, UNLOAD = "load bucket from Access2 stage", "unload bucket onto Access2 stage"
INIT = [
    (H, WARM),
    (S, "initialize incubator"),
    (S, "set CO2"),
    (V, "initialize centrifuge and Access2"),
    (V, "home rotor"),
    (A, "home PF400"),
]
GROUPS = (("P1", "P2"), ("P3", "P4"), ("P5", "CW"))


def slot(p):
    return "IN_1" if p == "CW" else f"STX_C1_L{p[1:]}"


def rotor(i):
    return f"HETTICH_POSITION_{i}"


def bucket(i):
    return f"VSPIN_BUCKET_{i}"


def port_device(pos):
    if pos.startswith("HETTICH"):
        return H
    if pos.startswith("STX"):
        return S
    if pos.startswith("VSPIN"):
        return V
    if pos == READER:
        return R
    return None


def ts(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def union(intervals):
    total = 0.0
    end = float("-inf")
    for a, b in sorted(intervals):
        total += max(0, b - max(end, a))
        end = max(end, b)
    return total


def capture(path):
    raw = Path(path).read_bytes()
    data = json.loads(raw)
    assert data["source"] == "platform" and data["device_set"] == "sim-1"
    assert data["platform_run_id"] == "5f456f1c-a68b-4b1b-8200-8b6e7f185e9d"
    samples, intervals, starts = defaultdict(list), defaultdict(list), {}
    waits, overhead, spin_receipts = [], [], set()
    station_visits = defaultdict(list)
    read_entry_delays = []
    last_read_entry = None
    prior = None
    route = None
    first = last = None
    op_role = {
        **{op: dev for dev, op in INIT},
        OPEN: H,
        CLOSE: H,
        HSPIN: H,
        VSPIN: V,
        LOAD: V,
        UNLOAD: V,
        STORE: S,
        UNSTORE: S,
        ARM: A,
        READ: R,
        EXT: R,
        RET: R,
    }
    for e in data["events"]:
        p, kind = e["payload"], e["kind"]
        if kind == "action.requested":
            route = p["from"], p["to"]
        if kind == "instrument.measurement" and last_read_entry is not None:
            read_entry_delays.append(ts(p["read_started_at"]) - last_read_entry)
        if kind == "plate.spin.observed":
            spin_receipts.add((p["started_at"], p["ended_at"]))
        if kind not in ("instrument.operation.started", "instrument.operation.completed"):
            continue
        op = p["operation"]
        dev = op_role[op]
        t = ts(e["timestamp"])
        if kind.endswith("started"):
            assert dev not in starts
            starts[dev] = (op, t)
            if first is None:
                first = t
            if prior is not None and t >= prior:
                gap = t - prior
                # Serial baseline. Large gaps are the intentional timed waits; keep them out of dispatch costs.
                if gap > 5:
                    waits.append({"before": op, "end_sequence": e["sequence"], "s": round(gap, 3)})
                else:
                    overhead.append(gap)
        else:
            previous_op, start = starts.pop(dev)
            assert op == previous_op and t >= start
            intervals[dev].append((start, t))
            samples[op].append(p["duration_s"])
            if op == READ:
                last_read_entry = start
            if op == ARM:
                for pos in route:
                    if port_device(pos):
                        station_visits[port_device(pos)].append((start, t))
                samples[route].append(p["duration_s"])
            prior = last = t
    elapsed = last - first
    by_device = {
        dev: {"busy_s": round(union(rows), 3), "idle_s": round(elapsed - union(rows), 3)}
        for dev, rows in intervals.items()
    }
    for dev, rows in intervals.items():
        by_device[dev]["command_or_arm_at_station_s"] = round(union(rows + station_visits[dev]), 3)
    active = union([row for rows in intervals.values() for row in rows])
    result = data.get("reported_result") or {}
    profile = {
        "source": "platform",
        "run": data["platform_run_id"],
        "sha256": hashlib.sha256(raw).hexdigest(),
        "event_count": len(data["events"]),
        "status": data["workflow_status"],
        "official_makespan_s": result.get("makespan_s"),
        "first_to_last_completed_operation_s": elapsed,
        "outer_operation_union_s": active,
        "outer_operation_sum_s": sum(b - a for rows in intervals.values() for a, b in rows),
        "all_devices_idle_s": elapsed - active,
        "by_device": by_device,
        "gaps_over_5s": waits,
        "dispatch_gap_median_s": median(overhead),
        "dispatch_gap_max_s": max(overhead),
        "read_entry_to_command_max_s": max(read_entry_delays),
        "unique_inner_spin_s": sum(ts(b) - ts(a) for a, b in spin_receipts),
        "durations_s": {
            str(k): {"n": len(v), "min": min(v), "median": median(v), "max": max(v)} for k, v in samples.items()
        },
    }
    return profile, samples


class Schedule:
    def __init__(self, profile, samples, mode, seed=0):
        self.rows = []
        self.rng = Random(seed)
        self.free = defaultdict(float)
        self.samples, self.mode = samples, mode
        self.gap = profile["dispatch_gap_median_s"] if mode == "nominal" else profile["dispatch_gap_max_s"]
        self.first = {}

    def add(self, t, op, devs, **info):
        devs = sorted(set(devs))
        start = max(t, *(self.free[d] for d in devs)) + (self.gap if self.rows else 0)
        sample = self.samples[op]
        if op == ARM and self.mode == "nominal":
            sample = self.samples.get((info["src"], info["dst"]), sample)
        # Stress covers a changed approach station with the slowest full arm move in the capture.
        duration = median(sample) if self.mode == "nominal" else max(sample)
        if self.mode == "stress":
            duration = 1.10 * duration + 1
        if self.mode == "jitter":
            # Per-call resampling; additional nonnegative jitter is an explicit sensitivity assumption.
            duration = self.rng.choice(sample) * self.rng.uniform(1, 1.10) + self.rng.uniform(0, 1)
        end = start + duration
        if op == WARM:
            info.update(target_c=37.0, required_observed_min_c=36.5)
        if op == "set CO2":
            info["target_percent"] = 5.0
        self.rows.append(dict(start=start, end=end, op=op, claims=devs, **info))
        for d in devs:
            self.free[d] = end
        return end

    def move(self, t, p, src, dst, op):
        mover = {ARM: A, STORE: S, UNSTORE: S, LOAD: V, UNLOAD: V}[op]
        claims = {mover, src, dst, port_device(src), port_device(dst)} - {None}
        return self.add(t, op, claims, p=p, src=src, dst=dst)

    def spin(self, t, pair, quick=False):
        if not quick:
            t = self.add(t, WARM, [H])
        if quick:
            return self.add(t, VSPIN, [V], pair=list(pair), speed_rpm=1000, runtime_s=20)
        return self.add(
            t,
            HSPIN,
            [H],
            pair=list(pair),
            target_rcf=300,
            target_speed=1600,
            runtime_s=60,
            time_at_speed=True,
            rcf_mode=True,
            ramp=9,
            brake=9,
            brake_cutoff_speed=50,
        )

    def stage(self, t, p):
        if p == "CW":
            return t
        return self.move(t, p, slot(p), PORT, UNSTORE)

    def read_store(self, t, p, n):
        t = self.add(t, RET, [R])
        if n == 2:
            t = max(t, self.first[p] + 560)
        t = self.add(t, READ, [R], p=p, read=n, wells=96, nm=492)
        if n == 1:
            self.first[p] = self.rows[-1]["start"]
        t = self.add(t, EXT, [R])
        t = self.move(t, p, READER, PORT, ARM)
        ret = self.add(t, RET, [R])
        loaded = self.move(t, p, PORT, slot(p), STORE)
        return max(ret, loaded)

    def exchange(self, t, old, new):
        for i, (p, q) in enumerate(zip(old, new, strict=True), 1):
            # Stage replacement during door motion. Its arm transfer clears STX before the reader return.
            exposed = self.add(t, OPEN, [H], position=i)
            staged = self.stage(t, q)
            ext = self.add(t, EXT, [R])
            pickup = self.move(max(exposed, ext), p, rotor(i), READER, ARM)
            placed = self.move(max(pickup, staged), q, slot(q) if q == "CW" else PORT, rotor(i), ARM)
            closed = self.add(placed, CLOSE, [H])
            stored = self.read_store(pickup, p, 1)
            t = max(stored, closed)
        return t

    def quick_spin(self, t, pair):
        # Keep plates in their own slots until preparation needs to start.
        t = max(t, min(self.first[p] for p in pair if p != "CW") + 420)
        for i, p in enumerate(pair, 1):
            if p == "CW":
                continue
            t = self.stage(t, p)
            t = self.move(t, p, PORT, STAGE, ARM)
            t = self.move(t, p, STAGE, bucket(i), LOAD)
        return self.spin(t, pair, quick=True)

    def second(self, t, p, i):
        taken = self.move(t, p, bucket(i), STAGE, UNLOAD)
        extended = self.add(t, EXT, [R])
        t = self.move(max(taken, extended), p, STAGE, READER, ARM)
        return self.read_store(t, p, 2)

    def first_p5(self, t):
        opened = self.add(t, OPEN, [H], position=1)
        extended = self.add(t, EXT, [R])
        t = self.move(max(opened, extended), "P5", rotor(1), READER, ARM)
        closed = self.add(t, CLOSE, [H])
        return max(closed, self.read_store(t, "P5", 1))

    def build(self):
        # Serial setup mirrors the validated device initialization order.
        t = 0
        for dev, op in INIT:
            t = self.add(t, op, [dev])
        g1, g2, g3 = GROUPS
        for i, p in enumerate(g1, 1):
            staged = self.stage(t, p)
            exposed = self.add(t, OPEN, [H], position=i)
            t = self.move(max(staged, exposed), p, PORT, rotor(i), ARM)
            t = self.add(t, CLOSE, [H])
        t = self.spin(t, g1)
        t = self.exchange(t, g1, g2)
        t = self.spin(t, g2)
        t = self.exchange(t, g2, g3)
        standstill = self.spin(t, g3)
        t = self.quick_spin(t, g1)  # asynchronous to G3's Hettich spin
        # Reserve a conservative first-read/return + subsequent bucket/reader handover before R2(P1).
        if max(t, standstill) + 90 <= self.first["P1"] + 635:
            t = self.first_p5(max(t, standstill))
            t = self.second(t, "P1", 1)
            t = self.second(t, "P2", 2)
        else:
            t = self.second(max(t, self.first["P1"] + 635 - 90), "P1", 1)
            if max(t, standstill) + 90 <= self.first["P2"] + 635:
                t = self.first_p5(max(t, standstill))
                t = self.second(t, "P2", 2)
            else:
                t = self.second(max(t, self.first["P2"] + 635 - 90), "P2", 2)
                t = self.first_p5(max(t, standstill))
        t = self.quick_spin(t, g2)
        t = self.second(t, "P3", 1)
        t = self.second(t, "P4", 2)
        t = self.add(t, OPEN, [H], position=2)
        t = self.move(t, "CW", rotor(2), STAGE, ARM)
        closed = self.add(t, CLOSE, [H])
        t = self.move(t, "CW", STAGE, bucket(2), LOAD)
        t = self.quick_spin(max(closed, t), g3)
        t = self.move(t, "CW", bucket(2), STAGE, UNLOAD)
        t = self.move(t, "CW", STAGE, "IN_1", ARM)
        self.second(t, "P5", 1)
        return sorted(self.rows, key=lambda r: r["start"])
