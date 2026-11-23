"""What the dashboard says before a fault runs (docs/05): what it does, what should happen.

Everything is generated from the scenario scripts, so a new or edited script explains itself.
The dashboard only displays these strings; it holds no scenario knowledge of its own.
"""

from __future__ import annotations

from typing import Any

from rig.scenario import (
    CheckSpec,
    EpochSpec,
    EventSpec,
    FinalStateSpec,
    Inject,
    MetricSpec,
    NoEventSpec,
    RoleSpec,
    Scenario,
    Script,
    Step,
)

ROLE_WORDS = {
    "PRIMARY": "in command",
    "STANDBY": "on standby",
    "HALTED": "halted",
    "YIELDING": "handing over",
    "BOOT": "booting",
    "SILENT": "silent",
}
LADDER = [
    {"n": "L0", "name": "Log it"},
    {"n": "L1", "name": "Restart task"},
    {"n": "L2", "name": "Hand over"},
    {"n": "L3", "name": "Standby takes over"},
]
START = {"primary": "A", "standby": "B"}  # every suite scenario starts from the reset


def _dur(ms: float) -> str:
    return f"{ms / 1000:g} s" if ms >= 1000 and ms % 100 == 0 else f"{ms:g} ms"


class Names:
    """Resolves role names (primary, standby) to nodes, as far as a step's ``requires`` allows."""

    def __init__(self, roles: dict[str, str]) -> None:
        self.roles = roles

    def node(self, spec: str | None) -> str | None:
        if spec in ("A", "B"):
            return spec
        return self.roles.get(spec or "")

    def who(self, spec: str | None, start: bool = True) -> str:
        """ "Node A", or "The primary" (lower case mid-sentence) when it cannot be resolved."""
        node = self.node(spec)
        if node:
            return f"Node {node}"
        text = {"any": "Either node", "rig": "The rig"}.get(spec or "", f"The {spec}")
        return text if start else text[0].lower() + text[1:]


def does(inject: Inject | None, names: Names) -> str:
    """One sentence: what the fault does to the system."""
    if inject is None:
        return "Injects nothing; only watches."
    who = names.who(inject.target)
    proc = str(inject.args.get("process", "control"))
    texts = {
        "delay_cycle": f"Delays one cycle of the control task on {who} by "
        f"{inject.args.get('ms', 0)} ms. Nothing else is touched.",
        "hang": f"Stops the {proc} task on {who} from responding, as if it were stuck.",
        "crash_loop": f"Makes the {proc} task on {who} crash every time it starts, "
        "until the fault is cleared.",
        "freeze_node": f"Freezes {who} completely, as if it lost power. "
        "It stops sending heartbeats and commands.",
        "resume_node": f"Resumes {who} exactly where it was frozen.",
        "cut_link": "Blocks all traffic between the two nodes. Both keep running, "
        "and both can still reach the drone.",
        "restore_link": "Lets heartbeats flow between the two nodes again.",
        "recover": f"Clears every fault on {who} and lets it rejoin as standby.",
        "clear": f"Clears every fault on {who}.",
        "soft_reset": f"Restarts every process on {who}.",
    }
    return texts.get(inject.op, f"Applies {inject.op} to {who}.")


def target_tag(inject: Inject | None, names: Names) -> str:
    """The step list's tag: "primary · B", "A", or "link"."""
    if inject is None:
        return ""
    if inject.op in ("cut_link", "restore_link"):
        return "link"
    node = names.node(inject.target)
    if inject.target in ("primary", "standby"):
        return f"{inject.target} · {node}" if node else inject.target
    return node or str(inject.target)


def run_label(inject: Inject | None, names: Names) -> str:
    if inject is None:
        return "Run"
    if inject.op == "cut_link":
        return "Cut the link"
    node = names.node(inject.target)
    return f"Run on Node {node}" if node else "Run"


def _event_phrase(spec: EventSpec, names: Names) -> str:
    who, w = names.who(spec.node), spec.where
    on = w.get("on")
    phrases = {
        "deadline_missed": f"{who} logs a missed deadline",
        "process_restart": f"Health restarts {w.get('process', 'a task')} on "
        f"{names.who(spec.node, start=False)}",
        "process_started": f"The restarted {w.get('process', 'task')} checks in again",
        "yield_requested": f"{who} gives up command",
        "stand_down": f"{who} sees the higher epoch and stands down",
        "plant_crashed": "The drone hits the ground",
        "no_standby": f"{who} {'warns: no standby' if on else 'clears its no-standby warning'}",
        "peer_link_lost": f"{who} {'raises' if on else 'clears'} “peer link lost”",
    }
    if spec.type == "takeover":
        if w.get("kind") == "planned":
            text = f"{who} takes over (planned)"
        else:
            text = f"{who} counts {w.get('peer_misses', 3)} missed heartbeats and takes over"
    else:
        text = phrases.get(spec.type, f"{spec.type} from {names.who(spec.node, start=False)}")
    return f"{text} within {_dur(spec.within_ms)}"


SHORT_EVENTS = {
    "deadline_missed": "missed deadline",
    "process_restart": "restart",
    "process_started": "back",
    "yield_requested": "gave up",
    "takeover": "takeover",
    "stand_down": "stood down",
    "plant_crashed": "crashed",
}
SHORT_METRICS = {
    "takeover_ms": "takeover",
    "command_gap_ms": "gap",
    "restart_ms": "restart",
    "altitude_dev_m": "dip",
}


def short(spec: CheckSpec) -> str:
    """A word or two for a compact result chip ("takeover 85 ms")."""
    if isinstance(spec, EventSpec):
        on = spec.where.get("on")
        if spec.type == "no_standby":
            return "warned" if on else "standby back"
        if spec.type == "peer_link_lost":
            return "link lost" if on else "link back"
        return SHORT_EVENTS.get(spec.type, spec.type.replace("_", " "))
    if isinstance(spec, MetricSpec):
        return SHORT_METRICS[spec.metric]
    if isinstance(spec, RoleSpec):
        return "roles"
    if isinstance(spec, FinalStateSpec):
        return "final state"
    if isinstance(spec, EpochSpec):
        return "epoch"
    return "quiet"


def phrase(spec: CheckSpec, names: Names, limits: Any) -> dict[str, str]:
    """A check in plain words, and how to show its measured value (``unit``)."""
    return {**_phrase(spec, names, limits), "short": short(spec)}


def _phrase(spec: CheckSpec, names: Names, limits: Any) -> dict[str, str]:
    if isinstance(spec, EventSpec):
        return {"text": _event_phrase(spec, names), "unit": "at_ms"}
    if isinstance(spec, NoEventSpec):
        nouns = {"role_change": "role change", "takeover": "takeover", "process_restart": "restart"}
        noun = nouns.get(spec.type, spec.type)
        node = "" if spec.node == "any" else f" on {names.who(spec.node, start=False)}"
        return {"text": f"No {noun}{node} for {_dur(spec.for_ms)}", "unit": "none"}
    if isinstance(spec, RoleSpec):
        parts = [f"Node {n} {ROLE_WORDS.get(r, r.lower())}" for n, r in sorted(spec.roles.items())]
        return {"text": f"{' and '.join(parts)} within {_dur(spec.by_ms)}", "unit": "at_ms"}
    if isinstance(spec, EpochSpec):
        if spec.relative:
            text = "Epoch unchanged" if spec.value == 0 else f"Epoch goes up by {spec.value}"
        else:
            text = f"Epoch is {spec.value} at the end"
        return {"text": text, "unit": "epoch"}
    if isinstance(spec, FinalStateSpec):
        parts = []
        if spec.primary:
            parts.append(f"Node {spec.primary} in command")
        if spec.standby:
            parts.append(f"Node {spec.standby} on standby")
        if spec.epoch is not None:
            parts.append(f"epoch {spec.epoch}")
        if spec.all_healthy:
            parts.append("all healthy")
        return {"text": f"Back to {', '.join(parts)} within {_dur(spec.by_ms)}", "unit": "at_ms"}
    assert isinstance(spec, MetricSpec)
    limit = spec.max if spec.max is not None else limits.for_metric(spec.metric)
    texts = {
        "takeover_ms": (f"New primary's first command within {limit:g} ms", "ms"),
        "command_gap_ms": (f"Drone goes at most {limit:g} ms without a command", "ms"),
        "restart_ms": (f"Restarted task checks in within {limit:g} ms", "ms"),
        "altitude_dev_m": (f"Altitude stays within {limit:g} m of target", "m"),
    }
    text, unit = texts[spec.metric]
    return {"text": text, "unit": unit}


def _crashes(sc: Scenario) -> bool:
    """The scenario expects the drone to hit the ground (the baseline demo)."""
    return any(
        isinstance(c, EventSpec) and c.type == "plant_crashed" for st in sc.steps for c in st.expect
    )


def level(sc: Scenario) -> int | None:
    """The recovery-ladder level a scenario tests (docs/04), from what it injects."""
    found = None
    for st in sc.steps:
        op = st.inject.op if st.inject else None
        lv = {"delay_cycle": 0, "hang": 1, "crash_loop": 2}.get(op or "")
        if op == "freeze_node" and st.inject and st.inject.target == "primary":
            lv = 3
        if _crashes(sc):
            return None  # the baseline demo: no failover at all
        if lv is not None:
            found = lv if found is None else max(found, lv)
    return found


def level_tag(sc: Scenario) -> str:
    lv = level(sc)
    if lv is not None:
        return f"L{lv}"
    if any(st.inject and st.inject.op == "cut_link" for st in sc.steps):
        return "split"
    if _crashes(sc):
        return "demo"
    return "none"


def ladder_note(sc: Scenario) -> str:
    lv, tag = level(sc), level_tag(sc)
    if lv is not None:
        return f"This scenario tests level {lv} of the ladder."
    if tag == "split":
        return (
            "Split brain sits outside the ladder: the epoch number decides which node the "
            "drone obeys."
        )
    if tag == "demo":
        return "No failover at all: this shows what is at stake."
    return "Nothing on the ladder fires: the node in command carries on and warns."


def outcome(step: Step, names: Names, limits: Any) -> str:
    """A one-line expected outcome for the gauntlet's step list."""
    words = [
        phrase(c, names, limits)["text"].split(" within ")[0]
        for c in step.expect
        if isinstance(c, EventSpec | RoleSpec | NoEventSpec | FinalStateSpec)
    ][:2]
    epochs = [c for c in step.expect if isinstance(c, EpochSpec) and not c.relative]
    text = "; ".join(
        w if i == 0 or w.startswith("Node ") else w[0].lower() + w[1:] for i, w in enumerate(words)
    )
    if epochs:
        text += f"; epoch {epochs[0].value}"
    return text


def step_info(step: Step, roles: dict[str, str], limits: Any) -> dict[str, Any]:
    names = Names({**roles, **step.requires})
    return {
        "id": step.id,
        "name": step.name,
        "op": step.inject.op if step.inject else None,
        "target": target_tag(step.inject, names),
        "does": does(step.inject, names),
        "outcome": outcome(step, names, limits),
        "run_label": run_label(step.inject, names),
        "expect": [phrase(c, names, limits) for c in step.expect],
    }


def script_info(script: Script, key: str) -> dict[str, Any]:
    """Everything the dashboard shows about a script before it runs."""
    # Suite scenarios start from the reset; gauntlet steps carry their own ``requires``.
    roles = START if script.mode == "suite" else {}
    scenarios = []
    for sc in script.scenarios:
        steps = [step_info(st, roles, script.limits) for st in sc.steps]
        scenarios.append(
            {
                "id": sc.id,
                "name": sc.name,
                "level": level(sc),
                "level_tag": level_tag(sc),
                "ladder_note": ladder_note(sc),
                "does": " Then: ".join(s["does"] for s in steps),
                "run_label": steps[0]["run_label"] if steps else "Run",
                "steps": steps,
            }
        )
    return {
        "key": key,
        "name": script.name,
        "mode": script.mode,
        "limits": vars(script.limits),
        "settle_s": script.settle_s,
        "scenarios": scenarios,
    }
