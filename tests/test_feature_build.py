"""The feature-build job (step 11 part 3): plan, chunk ids, the build key, the pass-2 checkpoint check, the sealed-month
report guard (§7 rule 2b), parquet output, and the part-3 state carried across a session (checkpoint round trip)."""

from __future__ import annotations

import copy
import json
from datetime import date, timedelta
from types import SimpleNamespace

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from nqbot import calendar as cal_mod
from nqbot.checks import feature_build as fb
from nqbot.checks import feature_build_job as fbj
from nqbot.checks import session_build as sb
from nqbot.checks.step8b import Env
from nqbot.config import load_features
from nqbot.features.carry import CarryState
from nqbot.storage import atomic_write_json

LEDGER = {k: (f"2025-{k + 9:02d}" if k <= 3 else f"2026-{k - 3:02d}") for k in range(1, 13)}


@pytest.fixture
def env(paths, settings, log):
    s = copy.deepcopy(settings)
    s["months"] = dict(LEDGER)
    return Env(settings=s, features=load_features(), paths=paths, log=log, cal=cal_mod.load(), echo=lambda *_: None)


def write_backfill_plan(env, days):
    atomic_write_json(env.paths.data_dir / "jobs" / "databento_backfill" / "plan.json",
                      {"front": {"NQ": {d.isoformat(): "NQZ5" for d in days}, "ES": {d.isoformat(): "ESZ5" for d in days}}})


def trading_days(a: date, b: date, cal) -> list[date]:
    out, d = [], a
    while d <= b:
        if cal_mod.is_trading_day(d, cal):
            out.append(d)
        d += timedelta(days=1)
    return out


def test_parse_months():
    assert fb.parse_months("1-12") == list(range(1, 13))
    assert fb.parse_months("1-4,7") == [1, 2, 3, 4, 7]
    with pytest.raises(fb.BuildRefused):
        fb.parse_months("0-3")


def test_plan_chunks_and_key(env):
    days = trading_days(date(2025, 10, 1), date(2026, 1, 31), env.cal)
    write_backfill_plan(env, days)
    doc = fb.make_plan(env, [1, 2], batch=4)
    want = [d.isoformat() for d in days if date(2025, 10, 1) <= d <= date(2025, 11, 30)]
    assert doc["sessions"] == want
    ids = fbj.chunk_ids(doc)
    p1 = [c for c in ids if c.startswith("p1:")]
    p2 = [c for c in ids if c.startswith("p2:")]
    assert len(p1) == len(want) and len(p2) == 1          # pass 2: one chunk, a rolling pool (owner 2026-11-12)
    assert ids == [f"p0:warmup:{doc['key']}:{want[0]}"] + p1 + p2
    assert all(c.endswith(f":{doc['key']}:{want[0]}") for c in ids)
    assert p2[0].split(":")[1] == f"{want[0]}~{want[-1]}"
    assert fb.load_plan(env)["key"] == doc["key"]
    # any configuration change renames every chunk: the plan refuses until re-planned
    env.features = {**env.features, "zone_proximity": env.features["zone_proximity"] + 1}
    with pytest.raises(fb.BuildRefused, match="re-plan"):
        fb.load_plan(env)
    assert fb.build_key(env) != doc["key"]


def test_report_lists_development_dates_only(env):
    days = trading_days(date(2026, 3, 2), date(2026, 5, 29), env.cal)   # months 6 (dev), 7, 8 (walk-forward)
    write_backfill_plan(env, days)
    doc = fb.make_plan(env, [6, 7, 8], batch=4)
    key = doc["key"]
    for d in days:
        n = 10 if d.month == 3 else 7_777   # a walk-forward month's count would show
        atomic_write_json(fb.summary_file(env, key, d), {"pass2": {"events": n, "rows": n, "tradeable": 3,
                                                                   "labels": {"held": 6, "broke": 3, "timeout": 1},
                                                                   "day_type": "range", "build_sec": 1, "total_sec": 2,
                                                                   "skylit": "ok"}})
    text = fbj.write_report(env, doc).read_text(encoding="utf-8")
    for d in days:
        if d.month == 3:
            assert d.isoformat() in text
        else:
            assert d.isoformat() not in text, f"{d} (a walk-forward month) must appear as progress only"
    # owner 2026-11-20: months 7-12 as one progress line (sessions, passes done), never events or rows
    late = sum(1 for d in days if d.month != 3)
    assert "| 7 |" not in text and "| 8 |" not in text
    assert f"| 7-12 | {late} | 0 | {late} | not shown | not shown |" in text
    assert "7777" not in text and "7,777" not in text and str(7_777 * late) not in text
    assert "| 6 |" in text


def test_write_rows_float32_and_nulls(tmp_path):
    p = tmp_path / "x.parquet"
    fb.write_rows(p, [{"event_id": "a", "ts": 1_000_000_000_000_000_001, "x": 1.5, "flag": True, "s": None},
                      {"event_id": "b", "ts": 2, "x": None, "flag": False, "s": None}], {"day": "d"})
    t = pq.read_table(p)
    assert str(t.schema.field("x").type) == "float" and str(t.schema.field("ts").type) == "int64"
    assert t.column("ts").to_pylist()[0] == 1_000_000_000_000_000_001
    assert json.loads(t.schema.metadata[b"nqbot"])["day"] == "d"


def test_state_round_trip_and_digest():
    c = CarryState("NQ", retested=[{"level_id": "r", "price": 1.0, "type": "pdh", "session": "2026-03-05",
                                    "created_ns": 5}], touch_history=[{"t_touch": 1}], yesterday_day_type="trend")
    s = sb.DayState("2026-03-06", c.to_json(), CarryState("ES").to_json(), {"2026-03-06": [1.0, 2.0]})
    back = sb.DayState.from_json(json.loads(json.dumps(s.to_json())))
    assert back.digest() == s.digest()
    # a session mutating its carry never changes the state it started from
    c2 = CarryState.from_json(s.nq)
    c2.retested.append({"x": 1})
    assert len(s.nq["retested"]) == 1


def test_roll_shifts_retested_extremes():
    c = CarryState("NQ", retested=[{"level_id": "r", "price": 20_000.0, "type": "pdh", "session": "2026-03-05",
                                    "created_ns": 5}], retest_candidates=[{"price": 19_000.0, "type": "pdl",
                                                                          "session": "2026-03-05"}])
    c.shift(250.0)
    assert c.retested[0]["price"] == 20_250.0 and c.retest_candidates[0]["price"] == 19_250.0


@pytest.fixture(autouse=True)
def _no_engine_stage(monkeypatch):
    """FakeSF has no zones: the step-13b engine stage (events/, decisions/, ...; `tests/test_events_engine.py`) writes
    a marker file instead, so the pass-2 path is still exercised end to end."""
    from nqbot.events import build as ev_build

    def stub(base, sf, rows, damage_day, settings, key):
        (base / "events").mkdir(parents=True, exist_ok=True)
        (base / "events" / f"{sf.day_iso}.marker").write_text("x")
        return {"decisions": len(rows)}
    monkeypatch.setattr(ev_build, "write_session", stub)


class FakeSF:
    """Stands in for a built session (the real engine is covered by the lookahead and smoke tests)."""
    day_iso = "d"

    def __init__(self, n):
        from types import SimpleNamespace

        self.events = list(range(n))
        self.passes = 1
        self.book = SimpleNamespace(created={"z1": 0}, recomputes=3)
        self.es_book = SimpleNamespace(created={})
        self.labels = {}

    def structure_labels(self):   # SessionFeatures.structure_labels: the events' own labels
        return dict(self.labels)

    def touch_rows(self):
        return [{"event_id": f"e{k}", "ts": k, "tradeable": k % 2 == 0, "x": float(k)} for k in self.events]

    def daytype_rows(self):
        return [{"day": "d", "t": 1, "vwap_crosses": 0}]

    def outcome_rows(self):   # the shape of SessionFeatures.outcome_rows (t_resolved: a nanosecond time)
        return [{"event_id": f"e{k}", "day": "d", "label": "held", "t_resolved": 1_772_756_184_976_607_116 + k,
                 "extreme": 20_000.25, "run_pts": 21.5, "how": "held"} for k in self.events]

    def eod(self):
        return {"day_type": "range"}

    def level_timeline(self):
        return ([{"uid": "pdh-x", "key": "pdh_pdl", "times": [1, 2], "lo": [99.5, float("nan")], "hi": [100.5, float("nan")],
                  "spans": [[1, 2]], "freezes": [], "strike": None}], {"schema": 1, "em_nq": 250.0})


def test_two_passes_with_a_fake_build(env, monkeypatch):
    days = trading_days(date(2025, 9, 29), date(2025, 10, 10), env.cal)   # two warm-up sessions, then month 1
    write_backfill_plan(env, days)
    doc = fb.make_plan(env, [1], batch=2)
    plan_days = [date.fromisoformat(x) for x in doc["sessions"]]
    seen = []

    def fake_build(env_, day, state, pl, planned, damage, digest_salt=[""]):
        seen.append((day, state.day))
        out = sb.DayState(day.isoformat(), {"n": (state.nq.get("n", 0) + 1)}, {}, {})
        return sb.Built(FakeSF(3), out, {"skylit": "ok"})
    monkeypatch.setattr(sb, "build_day", fake_build)
    monkeypatch.setattr(sb, "warmup_state", lambda *a, **k: sb.DayState("2025-09-30", {"n": 0}, {}, {}))
    monkeypatch.setattr(sb, "load_damage", lambda env_: {})
    # the first session needs the warm-up state (chunk p0) first
    with pytest.raises(fb.BuildRefused, match="warm-up"):
        fb.build_day_cmd(env, plan_days[0], 1)
    assert fb.build_warmup_cmd(env) == 0 and fb.warmup_file(env, doc["key"], plan_days[0]).exists()
    # pass 2 of a session refuses before pass 1 wrote its checkpoint; pass 1 runs in order
    with pytest.raises(fb.BuildRefused, match="pass 1"):
        fb.build_day_cmd(env, plan_days[0], 2)
    with pytest.raises(fb.BuildRefused, match="previous session"):
        fb.build_day_cmd(env, plan_days[1], 1)
    for d in plan_days[:2]:
        assert fb.build_day_cmd(env, d, 1) == 0
    assert seen[0][1] == "2025-09-30" and seen[1][1] == plan_days[0].isoformat()
    for d in plan_days[:2]:
        assert not fb.pass2_done(env, doc["key"], d)
        assert fb.build_day_cmd(env, d, 2) == 0
        assert (fb.out_dir(env, doc["key"]) / "touches" / f"{d.isoformat()}.parquet").exists()
        lv, meta = fb.read_levels(fb.out_dir(env, doc["key"]) / "levels" / f"{d.isoformat()}.parquet")
        assert lv.num_rows == 1 and meta["em_nq"] == 250.0 and meta["day"] == d.isoformat()
        assert lv.column("lo").to_pylist()[0][0] == 99.5   # prices stay float64
        assert fb.pass2_done(env, doc["key"], d)
    t = pq.read_table(fb.out_dir(env, doc["key"]) / "touches" / f"{plan_days[0].isoformat()}.parquet")
    assert t.num_rows == 3
    s = json.loads(fb.summary_file(env, doc["key"], plan_days[0]).read_text(encoding="utf-8"))
    assert s["pass1"]["events"] == 3 and s["pass2"]["rows"] == 3 and s["pass2"]["day_type"] == "range"
    # a pass 2 whose end state differs from pass 1's checkpoint is refused
    monkeypatch.setattr(sb, "build_day", lambda *a, **k: sb.Built(FakeSF(1), sb.DayState("x", {"n": 99}, {}, {}),
                                                                   {}))
    with pytest.raises(fb.BuildRefused, match="differs"):
        fb.build_day_cmd(env, plan_days[1], 2)
    # a checkpoint that isn't the state after the planned session before the day is refused (never chained across)
    atomic_write_json(fb.state_file(env, doc["key"], plan_days[1]), sb.DayState("2025-10-01", {}, {}, {}).to_json())
    with pytest.raises(fb.BuildRefused, match="not after the planned session"):
        fb.build_day_cmd(env, plan_days[2], 1)


def test_full_warmup_builds_after_the_first_fold(env, monkeypatch):
    days = trading_days(date(2025, 9, 2), date(2025, 9, 12), env.cal)
    calls = []

    def fold(env_, pl, d, state, damage):
        calls.append(("fold", d))
        return sb.DayState(d.isoformat(), {"rth": [1]}, {"rth": [1]}, {})

    def build(env_, d, state, pl, planned, damage):
        calls.append(("build", d))
        return sb.Built(None, sb.DayState(d.isoformat(), state.nq, state.es, {}), {})
    monkeypatch.setattr(sb, "fold_only", fold)
    monkeypatch.setattr(sb, "build_day", build)
    nxt = date(2025, 9, 15)
    st = sb.warmup_state(env, {}, days + [nxt], nxt, {}, full=True)
    assert calls[0] == ("fold", days[0]) and all(k == "build" for k, _ in calls[1:]) and len(calls) == len(days)
    assert st.day == days[-1].isoformat()
    calls.clear()
    sb.warmup_state(env, {}, days + [nxt], nxt, {}, full=False)
    assert all(k == "fold" for k, _ in calls)


def test_read_rows_fills_columns_a_day_lacks(tmp_path):
    a, b = tmp_path / "a.parquet", tmp_path / "b.parquet"
    fb.write_rows(a, [{"event_id": "x", "qqq_lean": 0.5}], {})
    fb.write_rows(b, [{"event_id": "y", "skylit_missing": True}], {})
    t = fb.read_rows([a, b])
    assert t.num_rows == 2 and t.column("qqq_lean").to_pylist()[1] is None
    assert t.column("skylit_missing").to_pylist() == [None, True]


def test_plan_refuses_gaps_and_dark_pools(env):
    days = trading_days(date(2025, 10, 1), date(2026, 4, 30), env.cal)
    write_backfill_plan(env, days)
    with pytest.raises(fb.BuildRefused, match="not consecutive"):
        fb.make_plan(env, [1, 2, 4], batch=2)    # month 4 would start from month 2's end state
    env.features = {**env.features, "dp_in_model": True}
    with pytest.raises(fb.BuildRefused, match="dp_in_model"):
        fb.make_plan(env, [1], batch=2)


def test_write_rows_takes_every_rows_columns(tmp_path):
    # the first event is overnight (no golden-zone or RTH columns): later rows' columns must not be dropped
    p = tmp_path / "x.parquet"
    fb.write_rows(p, [{"event_id": "a", "ts": 1, "n": 2}, {"event_id": "b", "ts": 2, "n": 3, "gz_touch_number": 1}],
                  {})
    t = pq.read_table(p)
    assert t.column("gz_touch_number").to_pylist() == [None, 1]
    assert str(t.schema.field("n").type) == "int64" and str(t.schema.field("ts").type) == "int64"


def test_read_rows_mixes_whole_and_fractional_days(tmp_path):
    a, b = tmp_path / "a.parquet", tmp_path / "b.parquet"
    fb.write_rows(a, [{"event_id": "x", "tests_so_far_mean": 2}], {})      # every value whole that day
    fb.write_rows(b, [{"event_id": "y", "tests_so_far_mean": 1.5}], {})
    assert fb.read_rows([a, b]).column("tests_so_far_mean").to_pylist() == [2.0, 1.5]


def test_pass2_unfinished_session_is_built_again(env):
    key, d = "k", date(2025, 10, 1)
    atomic_write_json(fb.summary_file(env, key, d), {"pass1": {"events": 1}})   # stopped after the parquet files
    assert not fb.pass2_done(env, key, d)
    atomic_write_json(fb.summary_file(env, key, d), {"pass1": {}, "pass2": {"rows": 1}})
    assert fb.pass2_done(env, key, d)


class _Proc:
    """A child process stand-in: runs the command in this process, writes its output and peak line to the log."""

    def __init__(self, env, argv, log, fail_on=()):
        log.parent.mkdir(parents=True, exist_ok=True)
        try:
            if argv[1] == "build-warmup":
                rc = fb.build_warmup_cmd(env)
            else:
                d = date.fromisoformat(argv[2])
                rc = 7 if d in fail_on else fb.build_day_cmd(env, d, int(argv[4]))
        except fb.BuildRefused as e:
            rc, msg = 3, str(e)
        else:
            msg = "ok"
        log.write_text(f"{msg}\n{fbj.PEAK_TAG} 1.25\n", encoding="utf-8")
        self.returncode = rc

    def wait(self):
        return self.returncode

    def poll(self):
        return self.returncode


def _job_ctx(env, stop=lambda: None, workers=2):
    import logging

    return SimpleNamespace(settings=env.settings, paths=env.paths, log=logging.getLogger("t"), should_stop=stop,
                           max_workers=workers)


def test_job_runs_every_chunk_resumes_and_stops_on_failures(env, monkeypatch):
    from nqbot.checks import step8b_disloc
    from nqbot.jobs.runner import StopChunk

    days = trading_days(date(2025, 9, 29), date(2025, 10, 8), env.cal)
    write_backfill_plan(env, days)
    import nqbot.config as cfg
    monkeypatch.setattr(cfg, "load_features", lambda: env.features)
    doc = fb.make_plan(env, [1], batch=2)
    plan_days = [date.fromisoformat(x) for x in doc["sessions"]]

    def fake_build(env_, day, state, pl, planned, damage):
        return sb.Built(FakeSF(2), sb.DayState(day.isoformat(), {"n": 1}, {}, {}), {"skylit": "ok"})
    monkeypatch.setattr(sb, "build_day", fake_build)
    monkeypatch.setattr(sb, "warmup_state", lambda *a, **k: sb.DayState("2025-09-30", {}, {}, {}))
    monkeypatch.setattr(sb, "load_damage", lambda env_: {})
    monkeypatch.setattr(step8b_disloc, "free_mb", lambda: 64 * 1024)
    fail = set()
    monkeypatch.setattr(fbj, "_child", lambda argv, log: _Proc(env, argv, log, fail))
    job, ctx = fbj.FeatureBuildJob(), SimpleNamespace(**vars(_job_ctx(env)), sleep=lambda s: None)
    ids = job.chunks(ctx)
    assert ids[0].startswith("p0:")
    # a failing pass-2 session stops the chunk with status "failures" and names the session
    p1 = [c for c in ids if c.startswith("p0:") or c.startswith("p1:")]
    for c in p1:
        assert job.run_chunk(c, ctx) is not None
    assert job.run_chunk(p1[1], ctx) is None          # done already: skipped on resume
    fail.add(plan_days[1])
    p2 = [c for c in ids if c.startswith("p2:")]
    with pytest.raises(StopChunk) as ex:
        job.run_chunk(p2[0], ctx)
    assert ex.value.status == "failures" and str(plan_days[1]) in str(ex.value)
    assert fb.pass2_done(env, doc["key"], plan_days[0]) and not fb.pass2_done(env, doc["key"], plan_days[1])
    fail.clear()
    for c in p2:   # resume: only the unfinished session runs again
        job.run_chunk(c, ctx)
    assert all(fb.pass2_done(env, doc["key"], d) for d in plan_days)
    job.at_end(ctx)
    assert (env.paths.reports_dir / "step11" / "feature_build.md").exists()
    # too little memory for one session: a clean stop before anything runs
    monkeypatch.setattr(step8b_disloc, "free_mb", lambda: 1024)
    fb.summary_file(env, doc["key"], plan_days[0]).unlink()     # one pass-2 session has work again
    with pytest.raises(StopChunk, match="free"):
        job.run_chunk(p2[0], ctx)


def test_outcome_times_survive_the_file_exactly(tmp_path):
    # an outcome's t_resolved is a nanosecond time: it doesn't fit float32 (the cast raised) and must come back exact
    from nqbot.features import structure_label as slab
    from dataclasses import asdict
    lab = slab.Label("20260320T150000Z-z3", "held", 1_772_756_184_976_607_116, 20_000.25, 21.5, "held")
    rows = [{"event_id": lab.event_id, "day": "2026-03-20", **{k: v for k, v in asdict(lab).items() if k != "event_id"}},
            {"event_id": "eod-2026-03-20", "day": "2026-03-20", "label": "range", "how": "eod_day_type"}]
    p = tmp_path / "o.parquet"
    fb.write_rows(p, rows, {})
    t = pq.read_table(p)
    assert t.column("t_resolved").to_pylist() == [1_772_756_184_976_607_116, None]
    assert str(t.schema.field("extreme").type) == "float"
    big = tmp_path / "b.parquet"
    fb.write_rows(big, [{"event_id": "x", "count": 2**40}], {})
    assert pq.read_table(big).column("count").to_pylist() == [2**40]


def test_replan_never_inherits_another_chain(env, monkeypatch):
    days = trading_days(date(2025, 9, 29), date(2026, 1, 9), env.cal)
    write_backfill_plan(env, days)
    later = fbj.chunk_ids(fb.make_plan(env, [2, 3], batch=4))
    full = fbj.chunk_ids(fb.make_plan(env, [1, 2, 3], batch=4))
    # the same session in a chain with another first session is another chunk (the runner skips finished ids)
    assert not set(later) & set(full)
    short = fbj.chunk_ids(fb.make_plan(env, [1], batch=4))
    longer = fbj.chunk_ids(fb.make_plan(env, [1, 2], batch=4))
    # month 1's last batch holds fewer days than the same batch in the longer plan: a different chunk
    assert short[-1] not in longer and set(short[:-1]) <= set(longer)


def test_stale_checkpoints_are_built_again(env, monkeypatch):
    days = trading_days(date(2025, 9, 29), date(2025, 10, 10), env.cal)
    write_backfill_plan(env, days)
    doc = fb.make_plan(env, [1], batch=2)
    key = doc["key"]
    plan_days = [date.fromisoformat(x) for x in doc["sessions"]]

    def fake_build(env_, day, state, pl, planned, damage):
        return sb.Built(FakeSF(2), sb.DayState(day.isoformat(), {"n": state.nq.get("n", 0) + 1}, {}, {}),
                        {"skylit": "ok"})
    monkeypatch.setattr(sb, "build_day", fake_build)
    monkeypatch.setattr(sb, "warmup_state", lambda *a, **k: sb.DayState("2025-09-30", {"n": 0}, {}, {}))
    monkeypatch.setattr(sb, "load_damage", lambda env_: {})
    fb.build_warmup_cmd(env)
    for d in plan_days[:3]:
        fb.build_day_cmd(env, d, 1)
    for d in plan_days[:3]:
        fb.build_day_cmd(env, d, 2)
    assert all(fb.pass1_done(env, key, plan_days, d) and fb.pass2_done(env, key, d, plan_days) for d in plan_days[:3])
    # session 2's checkpoint rebuilt from another start (e.g. after a re-plan): sessions 2 and 3 are stale now
    atomic_write_json(fb.state_file(env, key, plan_days[0]), {**sb.DayState(plan_days[0].isoformat(), {"n": 99}, {},
                                                                            {}).to_json(), "source": "x"})
    assert fb.pass1_done(env, key, plan_days, plan_days[0]) is False
    assert not fb.pass1_done(env, key, plan_days, plan_days[1]) and not fb.pass2_done(env, key, plan_days[1], plan_days)
    with pytest.raises(fb.BuildRefused, match="another starting state"):
        fb.build_day_cmd(env, plan_days[1], 2)      # pass 2 never runs on a checkpoint from another start


def test_build_key_follows_the_code(env, monkeypatch):
    k0 = fb.build_key(env)
    monkeypatch.setattr(fb, "code_digest", lambda: "other")
    assert fb.build_key(env) != k0


# --- step 13-0 (owner 2026-11-09, SPEC §13 Q-dryrun13 (2), (6), (7)) -----------------------------------------------

def test_run_time_overrides_are_stored_keyed_and_applied(env):
    days = trading_days(date(2025, 10, 1), date(2026, 1, 31), env.cal)
    write_backfill_plan(env, days)
    base = fb.make_plan(env, [1, 2], batch=4)
    env.features = load_features()
    doc = fb.make_plan(env, [1, 2], batch=4, overrides=fb.parse_overrides(["zone_proximity=8", "flip_margin.vwap=2"]))
    assert doc["overrides"] == {"zone_proximity": 8, "flip_margin.vwap": 2} and doc["key"] != base["key"]
    assert (fb.build_plan_copy(env, doc["key"])).exists()
    fresh = Env(settings=env.settings, features=load_features(), paths=env.paths, log=env.log, cal=env.cal,
                echo=lambda *_: None)
    assert fb.load_plan(fresh)["key"] == doc["key"]                        # every session applies the plan's overrides
    assert fresh.features["zone_proximity"] == 8 and fresh.features["flip_margin"]["vwap"] == 2
    assert load_features()["zone_proximity"] == 5                          # the committed config is untouched


@pytest.mark.parametrize("bad", [["nope=1"], ["features_version=99"], ["tune_grids_13=1"], ["flip_margin.nope=1"],
                                 ["zone_proximity"]])
def test_bad_overrides_are_refused(env, bad):
    write_backfill_plan(env, trading_days(date(2025, 10, 1), date(2025, 11, 30), env.cal))
    with pytest.raises(fb.BuildRefused):
        fb.make_plan(env, [1, 2], overrides=fb.parse_overrides(bad))


def test_overrides_only_for_the_tuning_months(env):
    write_backfill_plan(env, trading_days(date(2025, 10, 1), date(2026, 3, 31), env.cal))
    with pytest.raises(fb.BuildRefused, match="months 1-4"):
        fb.make_plan(env, [1, 2, 3, 4, 5], overrides={"zone_proximity": 8})
    fb.make_plan(env, [1, 2, 3, 4, 5])                                     # without overrides: fine


def test_build_key_leaves_out_execution_settings(env):
    k0 = fb.build_key(env)
    for key, value in (("exit_slippage_ticks", 3), ("stop_buffer", 8), ("entry_ttl_sec", {"a": 5, "b": 5, "c": 30, "d": 30}),
                       ("lgbm_grid", {}), ("gates", {})):
        env.settings = {**env.settings, key: value}
        assert fb.build_key(env) == k0, key
    env.features = {**env.features, "tune_grids_13": {}}
    assert fb.build_key(env) == k0
    env.features = {**env.features, "zone_proximity": 8}
    assert fb.build_key(env) != k0
    env.settings = {**env.settings, "map_latency_sec": 2.0}
    assert fb.build_key(fb_env := env) != k0 and fb_env


def test_output_folders_per_key(env):
    a, b = fb.out_dir(env, "aaa"), fb.out_dir(env, "bbb")
    assert a != b and fb.events_dir(env, "aaa").parent == a and fb.pairs_dir(env, "aaa").name == "pairs"
    assert fb.paths_dir(env, "bbb").parent == b


def test_a_stored_build_is_found_by_its_key_after_a_version_bump(env):
    # owner 2026-12-04 (SPEC §13 Q-step14c): review rounds and compare-builds read version-40 builds after the bump
    base = env.paths.data_dir / "processed" / "features"
    old = base / f"v{int(env.features['features_version']) - 1}_k0ld"
    old.mkdir(parents=True)
    assert fb.out_dir(env, "k0ld") == old
    assert fb.out_dir(env, "knew") == base / f"v{env.features['features_version']}_knew"   # a new build: this version
    (base / f"v{int(env.features['features_version']) - 2}_k0ld").mkdir()
    with pytest.raises(fb.BuildRefused):
        fb.out_dir(env, "k0ld")


def test_write_rows_keeps_list_columns(tmp_path):
    p = tmp_path / "x.parquet"
    fb.write_rows(p, [{"event_id": "a", "founding_level_ids": ["l1", "l2"], "touch_idx": 3},
                      {"event_id": "b", "founding_level_ids": [], "touch_idx": 4}], {})
    t = fb.read_rows([p])
    assert t.column("founding_level_ids").to_pylist() == [["l1", "l2"], []]
    assert t.column("touch_idx").type == pa.int64()


# --- the rolling pass-2 pool, scheduling outside the build key (owner 2026-11-12, SPEC §13 Q-step13b (f)) ---------

class _SlowProc(_Proc):
    """A child that is still running for `polls` looks, then builds its session (in this process) and ends."""

    def __init__(self, env, argv, log, polls, seen, fail_on=()):
        self._args, self._polls, self._seen, self._fail = (env, argv, log), polls, seen, fail_on
        self.returncode = None
        seen["running"].add(argv[2])
        seen["started"].append(argv[2])
        seen["max"] = max(seen["max"], len(seen["running"]))

    def poll(self):
        if self.returncode is None:
            self._polls -= 1
            if self._polls <= 0:
                _Proc.__init__(self, *self._args, self._fail)
                self._seen["running"].discard(self._args[1][2])
                self._seen["ended"].append(self._args[1][2])
        return self.returncode


def _pool_setup(env, monkeypatch, batch=3):
    from nqbot.checks import step8b_disloc

    days = trading_days(date(2025, 9, 29), date(2025, 10, 10), env.cal)
    write_backfill_plan(env, days)
    import nqbot.config as cfg
    monkeypatch.setattr(cfg, "load_features", lambda: env.features)
    doc = fb.make_plan(env, [1], batch=batch)
    plan_days = [date.fromisoformat(x) for x in doc["sessions"]]
    monkeypatch.setattr(sb, "build_day", lambda env_, day, state, pl, planned, damage: sb.Built(
        FakeSF(2), sb.DayState(day.isoformat(), {"n": 1}, {}, {}), {"skylit": "ok"}))
    monkeypatch.setattr(sb, "warmup_state", lambda *a, **k: sb.DayState("2025-09-30", {}, {}, {}))
    monkeypatch.setattr(sb, "load_damage", lambda env_: {})
    monkeypatch.setattr(step8b_disloc, "free_mb", lambda: 64 * 1024)
    monkeypatch.setattr(fbj, "_grown_gb", lambda p: 0.0)
    job = fbj.FeatureBuildJob()
    ctx = SimpleNamespace(**vars(_job_ctx(env, workers=8)), sleep=lambda s: None)
    monkeypatch.setattr(fbj, "_child", lambda argv, log: _Proc(env, argv, log))
    ids = job.chunks(ctx)
    for c in ids[:-1]:
        job.run_chunk(c, ctx)
    # pass-1 build times (the pool starts the longest first)
    secs = {d: float(10 * (k % 4) + k) for k, d in enumerate(plan_days)}
    for d, s in secs.items():
        p = fb.summary_file(env, doc["key"], d)
        x = json.loads(p.read_text(encoding="utf-8"))
        x["pass1"]["build_sec"] = s
        atomic_write_json(p, x)
    return doc, plan_days, job, ctx, ids, secs


def test_pass2_is_one_chunk_run_as_a_rolling_pool_longest_first(env, monkeypatch):
    doc, plan_days, job, ctx, ids, secs = _pool_setup(env, monkeypatch, batch=3)
    p2 = [c for c in ids if c.startswith("p2:")]
    assert p2 == [f"p2:{plan_days[0]}~{plan_days[-1]}:{doc['key']}:{plan_days[0]}"]
    seen = {"running": set(), "started": [], "ended": [], "max": 0}
    polls = {d.isoformat(): (12 if k == 0 else 2) for k, d in enumerate(sorted(plan_days, key=lambda d: -secs[d]))}
    monkeypatch.setattr(fbj, "_child", lambda argv, log: _SlowProc(env, argv, log, polls[argv[2]], seen))
    job.run_chunk(p2[0], ctx)
    assert seen["started"] == [d.isoformat() for d in sorted(plan_days, key=lambda d: (-secs[d], d))]
    assert seen["max"] == 3                                   # never more than the plan's batch at once
    longest = seen["started"][0]
    # rolling: while the longest session runs, the others start as slots free up (fixed batches would wait for it)
    assert seen["ended"].index(longest) == len(plan_days) - 1 and len(plan_days) > 3
    assert all(fb.pass2_done(env, doc["key"], d, plan_days) for d in plan_days)
    assert job.run_chunk(p2[0], ctx) is None                  # done: nothing runs again


def test_pass2_pool_stops_starting_on_a_failure_or_a_stop_and_resumes(env, monkeypatch):
    from nqbot.jobs.runner import StopChunk

    doc, plan_days, job, ctx, ids, secs = _pool_setup(env, monkeypatch, batch=2)
    p2 = ids[-1]
    order = [d.isoformat() for d in sorted(plan_days, key=lambda d: (-secs[d], d))]
    seen = {"running": set(), "started": [], "ended": [], "max": 0}
    bad = {date.fromisoformat(order[1])}
    polls = {order[0]: 6, order[1]: 1}
    monkeypatch.setattr(fbj, "_child", lambda argv, log: _SlowProc(env, argv, log, polls.get(argv[2], 1), seen, bad))
    with pytest.raises(StopChunk) as ex:
        job.run_chunk(p2, ctx)
    assert ex.value.status == "failures" and order[1] in str(ex.value)
    assert seen["started"] == order[:2]                       # nothing new after the failure ...
    assert fb.pass2_done(env, doc["key"], date.fromisoformat(order[0]), plan_days)   # ... the running one finished
    # a stop (e.g. --until) after the next start: the running session finishes, the rest wait for the next run
    seen.update(running=set(), started=[], ended=[], max=0)
    bad.clear()
    calls = {"n": 0}

    def stop():
        calls["n"] += 1
        return "reached 07:30" if calls["n"] > 1 else None
    ctx2 = SimpleNamespace(**{**vars(ctx), "should_stop": stop})
    with pytest.raises(StopChunk, match="07:30"):
        job.run_chunk(p2, ctx2)
    assert seen["started"] == order[1:3] and set(seen["ended"]) == set(order[1:3])
    left = [d for d in plan_days if not fb.pass2_done(env, doc["key"], d, plan_days)]
    assert len(left) == len(plan_days) - 3
    seen.update(running=set(), started=[], ended=[], max=0)
    job.run_chunk(p2, ctx)                                    # resume: only the sessions not done
    assert sorted(seen["started"]) == sorted(d.isoformat() for d in left)
    assert all(fb.pass2_done(env, doc["key"], d, plan_days) for d in plan_days)


def test_pass2_pool_counts_what_running_sessions_will_still_grow_by(monkeypatch):
    grown = {1: 1.0, 2: 4.5, 3: 6.0}
    monkeypatch.setattr(fbj, "_grown_gb", lambda p: grown[p])
    # 20 GB free, the reserve, sessions of 4.5 GB: one at 1 GB may still grow by 3.5, the others are at their peak
    assert fbj.headroom_gb(20 * 1024, [1, 2, 3], 4.5) == pytest.approx(20 - fbj.MIN_FREE_GB_EXTRA - 3.5)
    assert fbj.headroom_gb(None, [1], 4.5) is None


def test_pass2_pool_waits_for_memory_and_refuses_when_not_even_one_fits(env, monkeypatch):
    from nqbot.checks import step8b_disloc
    from nqbot.jobs.runner import StopChunk

    doc, plan_days, job, ctx, ids, secs = _pool_setup(env, monkeypatch, batch=4)
    seen = {"running": set(), "started": [], "ended": [], "max": 0}
    # room for two sessions (free memory is read before each start; a new session has not grown yet)
    monkeypatch.setattr(step8b_disloc, "free_mb", lambda: (fbj.MIN_FREE_GB_EXTRA + 2 * 4.5 + 0.5) * 1024)
    monkeypatch.setattr(fbj, "_child", lambda argv, log: _SlowProc(env, argv, log, 3, seen))
    job.run_chunk(ids[-1], ctx)
    assert seen["max"] == 2 and all(fb.pass2_done(env, doc["key"], d, plan_days) for d in plan_days)
    fb.summary_file(env, doc["key"], plan_days[0]).unlink()
    monkeypatch.setattr(step8b_disloc, "free_mb", lambda: 6 * 1024)
    with pytest.raises(StopChunk, match="not enough for one"):
        job.run_chunk(ids[-1], ctx)


def test_the_memory_reserve_is_10_gb_for_the_runner_and_the_build_pool():
    # owner 2026-11-14: one reserve for the whole machine (was 4), room for other programs while a job runs
    from nqbot.jobs import runner

    assert fbj.MIN_FREE_GB_EXTRA == runner.RAM_RESERVE_GB == 10


def test_the_pool_logs_its_memory_figures_at_each_start_and_once_per_held_stretch(env, monkeypatch):
    from nqbot.checks import step8b_disloc

    doc, plan_days, job, ctx, ids, secs = _pool_setup(env, monkeypatch, batch=4)
    seen = {"running": set(), "started": [], "ended": [], "max": 0}
    lines: list[str] = []
    log = SimpleNamespace(info=lambda msg, *a: lines.append(msg % a), warning=lambda *a: None,
                          error=lambda *a: None)
    ctx = SimpleNamespace(**{**vars(ctx), "log": log})
    free = (fbj.MIN_FREE_GB_EXTRA + 2 * 4.5 + 0.5) * 1024      # room for two at once
    monkeypatch.setattr(step8b_disloc, "free_mb", lambda: free)
    monkeypatch.setattr(fbj, "_child", lambda argv, log_: _SlowProc(env, argv, log_, 3, seen))
    job.run_chunk(ids[-1], ctx)
    starts = [x for x in lines if ": starting " in x]
    held = [x for x in lines if "next session held" in x]
    assert len(starts) == len(plan_days)
    assert all(f"{free / 1024:.1f} GB free, 10.0 GB kept free, room " in x for x in starts + held)
    assert "0 running here" in starts[0] and "1 running here" in starts[1]
    # held while two run, logged once per stretch (each stretch ends with a start), never more than one per start
    assert 1 <= len(held) <= len(starts) - 1
    marks = ["h" if "next session held" in x else "s" for x in lines if "next session held" in x or ": starting " in x]
    assert "hh" not in "".join(marks)


def test_scheduling_is_outside_the_build_key():
    from pathlib import Path

    files = {Path(f).resolve() for f in fb.code_files()}
    assert Path(fbj.__file__).resolve() not in files          # the pool, chunks, children, report
    assert Path(fb.__file__).resolve() in files                # what a session builds and writes
    assert Path(sb.__file__).resolve() in files
