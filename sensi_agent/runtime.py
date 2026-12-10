"""Boiler run time from the thermostats: what each day's heating ran, kept for the gas estimates.

Recorded here whether or not National Grid is set up, and offered over the agent bus as
`sensi_runtime`, so whatever prices the gas can ask for it.
"""

from __future__ import annotations

import time
from datetime import date, datetime, timedelta
from datetime import time as clock

from .state import State
from .watch import GAP, action

HEATING = ("heat", "aux")
KEEP_DAYS = 800  # two heating seasons and a bit


class RunTime:
    def __init__(self, state: State):
        self.state = state

    @property
    def data(self) -> dict:
        return self.state["gas"]  # the key it has always lived under, so the history stays

    @property
    def days(self) -> dict:
        return self.data.get("days", {})

    def observe(self, thermostats: dict, now: float | None = None) -> None:
        """Called with each state event. The time since the last one counts as whatever was happening
        then: the boiler for either thermostat calling, since they share it. Time the agent wasn't
        watching counts as neither, so a bill's share of it can be allowed for."""
        now = time.time() if now is None else now
        calling = sorted(e["name"] for e in thermostats.values()
                         if action(e.get("state") or {}) in HEATING and now - e.get("seen", 0) < GAP
                         and str((e.get("state") or {}).get("status")).lower() == "online")
        last = self.data.get("last")
        if last and 0 < now - last["at"] < GAP:
            self._add(last["at"], now, last["calling"])
        self.data["last"] = {"at": now, "calling": calling}

    def _add(self, start: float, end: float, calling: list[str]) -> None:
        days = self.data.setdefault("days", {})
        while start < end:
            local = datetime.fromtimestamp(start)
            midnight = datetime.combine(local.date() + timedelta(days=1), clock()).timestamp()
            part = min(end, midnight) - start
            entry = days.setdefault(local.date().isoformat(), {"watched": 0, "boiler": 0, "thermostats": {}})
            entry["watched"] += part
            if calling:
                entry["boiler"] += part
                for name in calling:
                    entry["thermostats"][name] = entry["thermostats"].get(name, 0) + part
            start += part
        for old in sorted(days)[:-KEEP_DAYS]:
            del days[old]

    def runtime(self, first: str, stop: str) -> dict:
        """Seconds watched, boiler running and each thermostat calling for heat, per day from `first`
        up to but not including `stop` (YYYY-MM-DD), with every thermostat's name."""
        a, b = date.fromisoformat(first), date.fromisoformat(stop)  # ValueError for anything else
        if not a < b or (b - a).days > KEEP_DAYS:
            raise ValueError(f"first must come before stop, at most {KEEP_DAYS} days apart")
        names = sorted({e["name"] for e in self.state["thermostats"].values() if e.get("name")})
        return {"thermostats": names,
                "days": {d: v for d, v in sorted(self.days.items()) if first <= d < stop}}
