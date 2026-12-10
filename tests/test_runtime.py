from datetime import datetime

import pytest

from sensi_agent.__main__ import bus_tools
from sensi_agent.bus import Runtime
from sensi_agent.runtime import RunTime
from sensi_agent.state import State
from sensi_agent.watch import Watcher


def ts(text: str) -> float:
    return datetime.fromisoformat(text).timestamp()


@pytest.fixture
def state(tmp_path):
    return State(str(tmp_path / "state.json"))


@pytest.fixture
def rt(state):
    return RunTime(state)


def thermostat(name, heat=0, seen=0.0, status="online", cool=0):
    return {"name": name, "seen": seen, "state": {"status": status, "demand_status": {"heat": heat, "cool": cool}}}


def test_time_counts_as_what_was_happening_before(rt):
    start = ts("2026-01-10T12:00:00")
    rt.observe({"a": thermostat("Hallway", 100, start)}, start)
    rt.observe({"a": thermostat("Hallway", 0, start + 60)}, start + 60)
    rt.observe({"a": thermostat("Hallway", 0, start + 120)}, start + 120)
    day = rt.data["days"]["2026-01-10"]
    assert day["boiler"] == 60 and day["watched"] == 120 and day["thermostats"] == {"Hallway": 60}


def test_both_thermostats_calling_count_once_for_the_boiler(rt):
    start = ts("2026-01-10T12:00:00")
    both = {"a": thermostat("Hallway", 100, start), "b": thermostat("Upstairs", 50, start)}
    rt.observe(both, start)
    rt.observe({k: {**v, "seen": start + 60} for k, v in both.items()}, start + 60)
    day = rt.data["days"]["2026-01-10"]
    assert day["boiler"] == 60 and day["thermostats"] == {"Hallway": 60, "Upstairs": 60}


def test_ac_burns_no_gas(rt):
    start = ts("2026-07-10T12:00:00")
    rt.observe({"a": thermostat("Hallway", cool=100, seen=start)}, start)
    rt.observe({"a": thermostat("Hallway", cool=100, seen=start + 60)}, start + 60)
    assert rt.data["days"]["2026-07-10"]["boiler"] == 0


def test_an_outage_counts_as_neither(rt):
    start = ts("2026-01-10T12:00:00")
    rt.observe({"a": thermostat("Hallway", 100, start)}, start)
    rt.observe({"a": thermostat("Hallway", 100, start + 3600)}, start + 3600)
    assert "days" not in rt.data


def test_offline_or_stale_thermostat_is_not_calling(rt):
    start = ts("2026-01-10T12:00:00")
    rt.observe({"a": thermostat("Hallway", 100, start, status="offline")}, start)
    assert rt.data["last"]["calling"] == []
    rt.observe({"a": thermostat("Hallway", 100, start - 3600)}, start + 60)
    assert rt.data["last"]["calling"] == []


def test_a_run_over_midnight_splits(rt):
    start = ts("2026-01-10T23:59:30")
    rt.observe({"a": thermostat("Hallway", 100, start)}, start)
    rt.observe({"a": thermostat("Hallway", 100, start + 60)}, start + 60)
    assert rt.data["days"]["2026-01-10"]["boiler"] == 30 and rt.data["days"]["2026-01-11"]["boiler"] == 30


def test_run_time_survives_a_restart(state, rt):
    start = ts("2026-01-10T12:00:00")
    rt.observe({"a": thermostat("Hallway", 100, start)}, start)
    rt.observe({"a": thermostat("Hallway", 100, start + 60)}, start + 60)
    state.save()
    assert RunTime(State(state.path)).data["days"]["2026-01-10"]["boiler"] == 60


def test_runtime_returns_days_in_range(state, rt):
    state["thermostats"]["a"] = {"name": "Hallway"}
    state["gas"]["days"] = {d: {"watched": 86400, "boiler": 3600, "thermostats": {"Hallway": 3600}}
                            for d in ("2026-01-09", "2026-01-10", "2026-01-11")}
    out = rt.runtime("2026-01-10", "2026-01-12")
    assert sorted(out["days"]) == ["2026-01-10", "2026-01-11"] and out["thermostats"] == ["Hallway"]


@pytest.mark.parametrize("first, stop", [("2026-01-12", "2026-01-10"), ("yesterday", "2026-01-10"),
                                         ("2024-01-01", "2026-12-01")])
def test_runtime_rejects_bad_dates(rt, first, stop):
    with pytest.raises(ValueError):
        rt.runtime(first, stop)


def test_runtime_tool_and_no_gas_tool(state, rt):
    tools = {t.name: t for t in bus_tools(Runtime("sensi"), Watcher(state, 10), state, rt)}
    assert "sensi_runtime" in tools and "sensi_gas_cost" not in tools
    assert all(t.read_only for t in tools.values())


def test_national_grid_is_gone(monkeypatch):
    import importlib.util

    from sensi_agent.config import Config
    assert importlib.util.find_spec("sensi_agent.gas") is None
    for key in ("SENSI_CLIENT_ID", "SENSI_CLIENT_SECRET", "SENSI_REFRESH_TOKEN"):
        monkeypatch.setenv(key, "x")
    monkeypatch.setenv("NATIONALGRID_USERNAME", "u")  # left over in an old env: ignored, not an error
    cfg = Config.from_env()
    assert not hasattr(cfg, "nationalgrid_username") and not hasattr(cfg, "gas_report_day")
