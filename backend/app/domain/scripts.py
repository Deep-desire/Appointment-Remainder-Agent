"""The nine things the agent says, and the variables they may contain."""

import re
from collections.abc import Mapping
from typing import Literal, get_args

ScriptKind = Literal[
    "greeting",
    "reminder",
    "confirmed",
    "reschedule",
    "rescheduled",
    "cancel",
    "cancelled",
    "unknown",
    "closing",
]
SCRIPT_KINDS: tuple[str, ...] = get_args(ScriptKind)
VARIABLES = frozenset(
    {"name", "business", "agent", "service", "staff", "date", "time", "place", "prep", "slots"}
)
_BRACED = re.compile(r"\{([^{}]*)\}")


def unknown_variables(template: str) -> list[str]:
    return [m.group(0) for m in _BRACED.finditer(template) if m.group(1) not in VARIABLES]


def render(template: str, values: Mapping[str, str]) -> str:
    filled = _BRACED.sub(lambda m: values.get(m.group(1), m.group(0)), template)
    return re.sub(r"\s{2,}", " ", filled).strip()
