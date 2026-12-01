"""Offline v1 fixtures. Durations for untimed operations are test estimates in seconds."""

from datetime import UTC, datetime, timedelta
from itertools import combinations

import pytest

from nightshift.contracts import Action, ErrorEnvelope, ExecutionEvent, LabState, Schedule, Window, WorkflowPlan
from nightshift.scheduling import makespans, replan, schedule

AT = datetime(2026, 12, 1, tzinfo=UTC)
SPIN = "centrifuge_controller.start"


def act(key, resources=(), *, kind="device", op="fixture.operation", params=None, after=(), window=None, move=None):
    effects = {"plate_move": dict(zip(("plate", "from", "to"), move, strict=True))} if move else {}
    return Action(
        action_id=key,
        kind=kind,
        operation=op,
        parameters=params or {},
        resources=tuple(resources),
        requirement_ids=(),
        depends_on=tuple(after),
        window=window,
        expected_effects=effects,
    )


def win(anchor, lo, hi, edge="start"):
    return Window(anchor_action_id=anchor, anchor_edge=edge, earliest_s=lo, latest_s=hi)


def wait(key, duration, **kwargs):
    return act(key, kind="wait", op="wait", params={"duration_s": duration}, **kwargs)


def plan(*actions):
    return WorkflowPlan(experiment_id="offline", plan_version="v1", reason="scheduler fixture", actions=actions)


def state(estimates=None, *, plates=None, empty=(), pairs=(), offset=0, **resources):
    return LabState(
        timestamp=AT + timedelta(seconds=offset),
        connection="connected",
        source="local_mock",
        evidence_ids=("mock-observation",),
        plate_locations=plates or {},
        resource_states={
            "duration_estimates_s": estimates or {},
            "balanced_pairs": list(pairs),
            "workcell.empty_locations": list(empty),
            **resources,
        },
    )


def times(p, result, baseline=False):
    """Independently verify every dependency, resource and window in the returned wire payload."""
    assert isinstance(result, Schedule), result
    assert Schedule.model_validate_json(result.model_dump_json()) == result
    rows = result.baseline if baseline else result.intervals
    index = {r.action_id: r for r in rows}
    assert len(rows) == len(index) == len(p.actions)
    for a in p.actions:
        r = index[a.action_id]
        assert r.resources == a.resources
        assert all(index[parent].end_s <= r.start_s for parent in a.depends_on)
        if a.window:
            anchor = index[a.window.anchor_action_id]
            origin = anchor.start_s if a.window.anchor_edge == "start" else anchor.end_s
            assert a.window.earliest_s <= r.start_s - origin <= a.window.latest_s
        if a.kind == "wait":
            assert r.end_s - r.start_s >= a.parameters["duration_s"]
    for left, right in combinations(rows, 2):
        if baseline or set(left.resources).intersection(right.resources):
            assert min(left.end_s, right.end_s) <= max(left.start_s, right.start_s)
    return index


def failed(result, rule):
    assert isinstance(result, ErrorEnvelope), result
    assert result.code == f"schedule.{rule}"
    assert result.issues[0].remediation


def test_disjoint_devices_overlap_and_both_robot_and_instrument_lock():
    p = plan(
        act("transfer", ["robot", "reader"]),
        act("prewarm", ["hettich"]),
        act("read", ["reader"], after=["transfer"]),
        act("fetch", ["robot"], after=["transfer"]),
    )
    result = schedule(p, state(dict(transfer=10, prewarm=95, read=15, fetch=12)))
    r = times(p, result)
    times(p, result, baseline=True)
    assert r["transfer"].start_s == r["prewarm"].start_s == 0
    assert r["read"].start_s == r["fetch"].start_s == 10
    assert makespans(result) == {
        "predicted_makespan_s": 95,
        "predicted_sequential_makespan_s": 132,
        "measured_makespan_s": None,
    }


def test_inclusive_start_window_can_require_overlap_and_exclude_serial_comparator():
    p = plan(wait("incubate", 60), wait("measure", 5, window=win("incubate", 30, 30)))
    result = schedule(p, state())
    assert times(p, result)["measure"].start_s == 30
    assert result.baseline == ()
    assert makespans(result)["predicted_sequential_makespan_s"] is None


def test_resource_conflict_and_strict_window_are_infeasible():
    p = plan(act("anchor", ["reader"]), act("next", ["reader"], window=win("anchor", 10, 10)))
    result = schedule(p, state({"anchor": 11, "next": 1}))
    failed(result, "timing")
    assert result.issues[0].action_id in {"anchor", "next"}


@pytest.mark.parametrize("estimate", [59.99, False, -1, "60"])
def test_duration_estimate_cannot_shorten_or_coerce_a_mandatory_wait(estimate):
    p = plan(wait("settle", 60))
    result = schedule(p, state({"settle": estimate}))
    failed(result, "duration" if estimate == 59.99 else "number")


def test_greedy_leaves_room_for_tight_deadline_and_can_shift_a_free_anchor():
    # The long work appears first. Starting it at zero would miss a fixed window
    # after T0. The independent preparation also forces T0 to move later.
    p = plan(
        act("background", ["reader"]),
        wait("t0", 1),
        wait("prep", 30),
        act("kinetic", ["reader"], after=["prep"], window=win("t0", 5, 5)),
    )
    result = schedule(p, state({"kinetic": 5, "background": 85}))
    r = times(p, result)
    assert r["kinetic"].start_s == 30 and r["t0"].start_s == 25
    assert r["background"].start_s == r["kinetic"].end_s


@pytest.mark.parametrize(
    ("plates", "pairs", "rule"),
    [
        ({"P": "VSPIN_BUCKET_1"}, [], "opposite_slots"),
        ({"P": "VSPIN_BUCKET_1", "CW": "VSPIN_BUCKET_2"}, [["P", "other"]], "balance"),
        ({"P": "VSPIN_BUCKET_1", "CW": "VSPIN_BUCKET_1"}, [["P", "CW"]], "inventory"),
    ],
)
def test_spin_requires_distinct_confirmed_balanced_occupants(plates, pairs, rule):
    spin = act("spin", ["vspin"], op=SPIN, params={"duration": 20})
    failed(schedule(plan(spin), state({"spin": 35}, plates=plates, pairs=pairs)), rule)


@pytest.mark.parametrize(("difference", "ok"), [(2.0, True), (2.01, False)])
def test_measured_mass_balance_limit_is_inclusive(difference, ok):
    p = plan(
        act("weigh", kind="compute", op="balance.check", params={"max_difference_g": 2}),
        act("spin", ["hettich"], op=SPIN, after=["weigh"]),
    )
    s = state(
        {"spin": 265},
        plates={"sample": "HETTICH_POSITION_2", "CW": "HETTICH_POSITION_1"},
        **{"hettich.config": {"runtime": 120}, "plate_masses_g": {"sample": 90, "CW": 90 + difference}},
    )
    result = schedule(p, s)
    if ok:
        assert times(p, result)["spin"].end_s == 265
    else:
        failed(result, "balance")


def test_ordered_configuration_sets_mandatory_hettich_runtime():
    p = plan(
        act("configure", ["hettich"], op="centrifuge_controller.update", params={"runtime": 120}),
        act("spin", ["hettich"], op=SPIN, after=["configure"]),
    )
    s = state(dict(configure=2, spin=60), **{"hettich.config": {"runtime": 10}})
    failed(schedule(p, s), "duration")


def test_unknown_duration_stale_snapshot_and_existing_claim_are_explicit():
    p = plan(act("read", ["reader"]))
    failed(schedule(p, state()), "duration_unknown")
    failed(schedule(p, state().model_copy(update={"connection": "stale"})), "state")
    failed(schedule(p, state(**{"workcell.claims": ["robot"]})), "active_claims")


def test_unknown_transfer_destination_blocks_until_observed_empty():
    p = plan(act("move", ["robot"], move=("P", "IN_1", "READER")))
    failed(schedule(p, state({"move": 8}, plates={"P": "IN_1"})), "move_occupancy")
    times(p, schedule(p, state({"move": 8}, plates={"P": "IN_1"}, empty=["READER"])))


def test_five_kinetic_reads_anchor_to_start_of_first_read():
    actions = [
        act("mix", ["bioshake"], op="shaker_controller.start_for_time", params={"duration": 60}),
        act("warm", ["hettich"]),
    ]
    estimates = {"warm": 75}

    def move(key, origin, destination, mover, after, window=None):
        actions.append(act(key, [mover], move=("P", origin, destination), after=after, window=window))
        estimates[key] = 4
        return key

    previous = move("to-reader", "BIOSHAKE", "READER", "robot", ["mix", "warm"])
    for i in range(1, 6):
        window = None
        if i > 1:
            target = 300 * (i - 1)
            previous = move(
                f"fetch{i}", "STX_C1_L1", "STX_TRANSFER", "stx", [previous], window=win("read1", target - 100, target)
            )
            previous = move(f"load{i}", "STX_TRANSFER", "VSPIN_LOADER", "robot", [previous])
            previous = move(f"bucket{i}", "VSPIN_LOADER", "VSPIN_BUCKET_1", "vspin", [previous])
            spin = f"spin{i}"
            actions.append(act(spin, ["vspin"], op=SPIN, params={"duration": 20}, after=[previous]))
            estimates[spin] = 35
            previous = move(f"unload{i}", "VSPIN_BUCKET_1", "VSPIN_LOADER", "vspin", [spin])
            previous = move(f"carrier{i}", "VSPIN_LOADER", "READER", "robot", [previous])
            window = win("read1", target - 30, target + 30)
        actions.append(act(f"read{i}", ["reader"], after=[previous], window=window))
        estimates[f"read{i}"] = 8
        if i < 5:
            previous = move(f"return{i}", "READER", "STX_TRANSFER", "robot", [f"read{i}"])
            previous = move(f"incubate{i}", "STX_TRANSFER", "STX_C1_L1", "stx", [previous])
    p = plan(*actions)
    s = state(
        estimates,
        plates={"P": "BIOSHAKE", "CW": "VSPIN_BUCKET_2"},
        pairs=[["P", "CW"]],
        empty=["STX_TRANSFER", "STX_C1_L1", "READER", "VSPIN_LOADER", "VSPIN_BUCKET_1"],
    )
    result = schedule(p, s)
    r = times(p, result)
    assert r["warm"].start_s < r["mix"].end_s and r["mix"].end_s - r["mix"].start_s == 60
    assert r["read5"].start_s - r["read1"].start_s == 1170


def event(seq, kind, offset, action=None, **kw):
    return ExecutionEvent(
        event_id=f"e{seq}",
        run_id="run",
        sequence=seq,
        timestamp=AT + timedelta(seconds=offset),
        source="local_mock",
        kind=kind,
        plan_version="v1",
        action_id=action,
        payload=kw,
    )


def observed(seq, snapshot):
    return event(
        seq, "lab_state.observed", (snapshot.timestamp - AT).total_seconds(), **snapshot.model_dump(mode="json")
    )


def test_observed_times_reanchor_the_remainder_and_measured_scope_excludes_operator_time():
    p = plan(
        act("barcode", ["operator"]),
        act("read-a", ["reader"], after=["barcode"]),
        wait("read-b", 3, window=win("read-a", 5, 9), after=["read-a"]),
    )
    s = state(dict(barcode=1, **{"read-a": 1}), offset=22)
    history = [
        event(1, "action.started", 0, "barcode"),
        event(2, "action.completed", 16, "barcode"),
        event(3, "action.started", 17, "read-a"),
        event(4, "action.completed", 21, "read-a"),
    ]
    result = replan(p, s, [*history, observed(5, s)])
    r = times(p, result)
    assert (r["read-a"].start_s, r["read-a"].end_s, r["read-b"].start_s) == (17, 21, 22)
    assert result.baseline == ()
    assert makespans(result)["measured_makespan_s"] is None
    s2 = state(offset=32)
    result = replan(
        p,
        s2,
        [
            *history,
            observed(5, s),
            event(6, "action.started", 25, "read-b"),
            event(7, "action.completed", 29, "read-b"),
            observed(8, s2),
        ],
    )
    assert result.basis == "observed"
    assert makespans(result, action_ids=["read-a", "read-b"]) == {
        "predicted_makespan_s": None,
        "predicted_sequential_makespan_s": None,
        "measured_makespan_s": 12,
    }


@pytest.mark.parametrize("case", ["missing", "unknown", "gap", "duplicate", "version", "source", "scope", "late"])
def test_replanning_refuses_unsafe_or_missed_checkpoint(case):
    p = plan(wait("first", 1), wait("second", 3, window=win("first", 0, 3), after=["first"]))
    s = state(offset=4 if case == "late" else 2)
    start, end = event(1, "action.started", 0, "first"), event(2, "action.completed", 2, "first")
    if case == "missing":
        events = [start, observed(2, s)]
    else:
        changes = {
            "unknown": {"kind": "action.outcome_unknown"},
            "gap": {"sequence": 3},
            "duplicate": {"event_id": "e1"},
            "version": {"plan_version": "v2"},
            "source": {"source": "platform"},
            "scope": {"run_id": "other"},
        }
        events = [start, end.model_copy(update=changes.get(case, {})), observed(3, s)]
    result = replan(p, s, events)
    assert isinstance(result, ErrorEnvelope)
    assert result.code == {
        "late": "schedule.observed_timing",
        "missing": "schedule.checkpoint",
        "unknown": "schedule.unsafe_event",
    }.get(case, "schedule.history")


def test_slow_observation_updates_only_matching_pending_device_work():
    p = plan(
        act("first", ["reader"], params={"wells": 96}),
        act("same", ["reader"], params={"wells": 96}, after=["first"]),
        act("different", ["reader"], params={"wells": 2}, after=["same"]),
    )
    s = state({"same": 5, "different": 3}, offset=11)
    events = [event(1, "action.started", 0, "first"), event(2, "action.completed", 10, "first"), observed(3, s)]
    r = times(p, replan(p, s, events))
    assert (r["same"].start_s, r["same"].end_s, r["different"].end_s) == (11, 21, 24)
    assert s.resource_states["duration_estimates_s"]["same"] == 5


def test_observed_conflicting_claims_and_shortened_actual_work_fail():
    s = state(offset=10)
    p = plan(act("a", ["reader"]), act("b", ["reader"]))
    events = [
        event(1, "action.started", 0, "a"),
        event(2, "action.started", 1, "b"),
        event(3, "action.completed", 8, "b"),
        event(4, "action.completed", 10, "a"),
        observed(5, s),
    ]
    failed(replan(p, s, events), "observed_timing")
    p = plan(wait("a", 12))
    failed(replan(p, s, [events[0], event(2, "action.completed", 10, "a"), observed(3, s)]), "duration")


def test_workcell_receipt_pins_transfer_guards_current_occupancy_and_reserves_remainder():
    p = plan(
        act("in", ["robot"], move=("P", "IN_1", "READER")),
        act("out", ["robot"], move=("P", "READER", "OUT_1"), after=["in"]),
    )
    s = state({"out": 10}, plates={"P": "READER"}, empty=["IN_1", "OUT_1"], offset=15)
    begin = event(1, "workcell.transfer.started", 0, "in", **{"from": "IN_1", "to": "READER", "mover": "robot"})
    begin = begin.model_copy(update={"plate_id": "P"})
    end = event(2, "workcell.transfer.completed", 15, "in", start_event_id="e1", state=s.model_dump(mode="json"))
    end = end.model_copy(update={"plate_id": "P"})
    r = times(p, replan(p, s, [begin, end]))
    assert (r["in"].start_s, r["in"].end_s, r["out"].start_s) == (0, 15, 15)
    failed(replan(p, s, [begin, end.model_copy(update={"plate_id": "other"})]), "transfer")
    wrong = s.model_copy(update={"plate_locations": {"P": "OUT_1"}})
    failed(replan(p, wrong, [begin, end, observed(3, wrong)]), "checkpoint_location")


def test_unordered_configuration_cannot_silently_change_mandatory_spin_time():
    p = plan(
        act("spin", ["hettich"], op=SPIN),
        act("new-settings", ["hettich"], op="centrifuge_controller.update", params={"runtime": 180}),
    )
    s = state({"spin": 150, "new-settings": 2}, **{"hettich.config": {"runtime": 60}})
    failed(schedule(p, s), "config_order")


def test_fractional_seconds_keep_exact_window_bounds_and_claims():
    p = plan(
        wait("prior", 0.1),
        wait("anchor", 0.2, after=["prior"]),
        act("due", ["arm", "reader"], window=win("anchor", 0.3, 0.3, "end")),
    )
    result = schedule(p, state({"due": 2}))
    assert isinstance(result, Schedule) and result.intervals[-1].start_s == 0.6


def test_completed_label_cannot_override_unknown_outcome():
    s = state(offset=2)
    events = [
        event(1, "action.started", 0, "a"),
        event(2, "action.completed", 2, "a", outcome="unknown"),
        observed(3, s),
    ]
    failed(replan(plan(wait("a", 1)), s, events), "unsafe_event")


def test_unrepresentable_interval_never_disappears_off_the_wire():
    p = plan(wait("long", 1e20), wait("short", 0.000001, after=["long"]))
    failed(schedule(p, state()), "precision")


def test_vspin_reservation_includes_time_to_standstill():
    p = plan(act("spin", ["vspin"], op=SPIN, params={"duration": 20}))
    s = state({"spin": 20}, pairs=[["P", "CW"]], plates={"P": "VSPIN_BUCKET_1", "CW": "VSPIN_BUCKET_2"})
    failed(schedule(p, s), "spin_elapsed")


def test_shared_resource_order_releases_independent_downstream_work():
    # The first queued robot job can run during the separate instrument's service.
    p = plan(act("park", ["robot"]), act("deliver", ["robot"]), act("acquire", ["reader"], after=["deliver"]))
    result = schedule(p, state({"park": 8, "deliver": 2, "acquire": 12}))
    rows = times(p, result)
    times(p, result, baseline=True)
    assert rows["deliver"].end_s == rows["acquire"].start_s == rows["park"].start_s
    assert makespans(result) == {
        "predicted_makespan_s": 14,
        "measured_makespan_s": None,
        "predicted_sequential_makespan_s": 22,
    }


def test_installed_package_reviews_do_not_create_zero_second_execution_estimates():
    from pathlib import Path

    from nightshift.intake import extract_spec
    from nightshift.planning import build_plan

    protocols = Path(__file__).resolve().parents[2] / "challenges"
    for path in sorted(protocols.glob("level-[1-7]-*.md")):
        spec = extract_spec(path.stem, path.read_text())
        reviewed = build_plan(spec, [])
        result = schedule(reviewed, state())
        failed(result, "source_review_only")
        assert result.issues[0].severity == "unknown"
