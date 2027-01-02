"""Migration steps: the closed set of data changes a version may declare
(mini-apps/versions). They are data, never code: validated when an agent saves
a version, described in plain words on the publish page, and applied by the
service to every record of an app, shared and every person's own, after a
snapshot. A field is a top-level key of a record whose value is a JSON object;
other records are left as they are."""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from .config import MAX_NAME, MAX_RECORD_BYTES, MAX_RECORD_DEPTH, MAX_STEPS

NAME = re.compile(rf"[A-Za-z_][A-Za-z0-9_-]{{0,{MAX_NAME - 1}}}")
MAX_MAP = 200


class StepError(Exception):
    """A step that is malformed or cannot apply. `author` is whose `each` record
    stopped it, for the owner's pages only: never in the message, which agents
    get too, and never for a `mine` record, which is private."""

    def __init__(self, message: str, row: Row | None = None):
        super().__init__(message)
        self.author = row.person if row is not None and row.scope == "each" else None


@dataclass
class Row:
    """One record as migrations see it. `scope` is shared, mine or each, `person`
    the email of a mine or each record ('' for shared)."""

    scope: str
    person: str
    collection: str
    id: str
    value: Any
    changed: bool = False


def _name(step: dict[str, Any], key: str, i: int) -> str:
    v = step.get(key)
    if not isinstance(v, str) or not NAME.fullmatch(v):
        raise StepError(f"step {i + 1} ({step.get('op')}): {key} must be a name of letters, digits, _ and -")
    return v


def _depth_within(v: Any, limit: int) -> bool:
    """True when `v` nests no deeper than `limit` (a scalar is 1 deep)."""
    stack = [(v, 1)]
    while stack:
        cur, d = stack.pop()
        if d > limit:
            return False
        if isinstance(cur, dict):
            stack.extend((x, d + 1) for x in cur.values())
        elif isinstance(cur, list):
            stack.extend((x, d + 1) for x in cur)
    return True


def _scalar(v: Any) -> bool:
    return v is None or isinstance(v, (str, int, float, bool))


# op -> the keys it takes, besides op
OPS: dict[str, tuple[str, ...]] = {
    "rename_collection": ("from", "to"),
    "rename_field": ("collection", "from", "to"),
    "set_default": ("collection", "field", "value"),
    "map_values": ("collection", "field", "map"),
    "drop_field": ("collection", "field"),
    "drop_collection": ("collection",),
}


def validate(steps: Any) -> list[dict[str, Any]]:
    """The steps as stored, or StepError naming the first problem."""
    if steps is None:
        return []
    if not isinstance(steps, list):
        raise StepError("steps must be a list")
    if len(steps) > MAX_STEPS:
        raise StepError(f"at most {MAX_STEPS} steps per version")
    out = []
    for i, step in enumerate(steps):
        if not isinstance(step, dict):
            raise StepError(f"step {i + 1} must be an object")
        op = step.get("op")
        if op not in OPS:
            raise StepError(f"step {i + 1}: unknown op {str(op)[:40]!r}; the steps are: {', '.join(OPS)}")
        extra = set(step) - {"op", *OPS[op]}
        if extra:
            raise StepError(f"step {i + 1} ({op}): unexpected {', '.join(sorted(extra))}")
        clean: dict[str, Any] = {"op": op}
        for key in OPS[op]:
            if key == "value":
                if "value" not in step:
                    raise StepError(f"step {i + 1} ({op}): value is required")
                if len(json.dumps(step["value"])) > 4096:
                    raise StepError(f"step {i + 1} ({op}): value is too large")
                # It lands one level down in a record, which nests at most MAX_RECORD_DEPTH deep.
                if not _depth_within(step["value"], MAX_RECORD_DEPTH - 1):
                    raise StepError(f"step {i + 1} ({op}): value nests too deep")
                clean["value"] = step["value"]
            elif key == "map":
                m = step.get("map")
                if not isinstance(m, dict) or not m or len(m) > MAX_MAP:
                    raise StepError(f"step {i + 1} ({op}): map must be an object of 1 to {MAX_MAP} entries")
                for k, v in m.items():
                    if len(k) > 200 or not _scalar(v) or (isinstance(v, str) and len(v) > 200):
                        raise StepError(f"step {i + 1} ({op}): map entries must be short text to a short value")
                clean["map"] = dict(m)
            else:
                clean[key] = _name(step, key, i)
        if op in ("rename_collection", "rename_field") and clean["from"] == clean["to"]:
            raise StepError(f"step {i + 1} ({op}): from and to are the same")
        out.append(clean)
    return out


def _short(v: Any) -> str:
    text = json.dumps(v, ensure_ascii=False)
    return text if len(text) <= 60 else text[:57] + "..."


def describe(step: dict[str, Any]) -> str:
    """The step in plain words, for the publish page."""
    op = step["op"]
    if op == "rename_collection":
        return f"Renames the collection {step['from']} to {step['to']}."
    if op == "rename_field":
        return f"Renames the field {step['from']} to {step['to']} in every record of {step['collection']}."
    if op == "set_default":
        return (
            f"Sets {step['field']} to {_short(step['value'])} in every record of {step['collection']} "
            "that has no value for it."
        )
    if op == "map_values":
        pairs = ", ".join(f"{_short(k)} becomes {_short(v)}" for k, v in list(step["map"].items())[:10])
        more = "" if len(step["map"]) <= 10 else f", and {len(step['map']) - 10} more"
        return f"Changes {step['field']} in {step['collection']}: {pairs}{more}."
    if op == "drop_field":
        return f"Removes the field {step['field']} from every record of {step['collection']}."
    return f"Removes the collection {step['collection']} and every record in it."


def apply(steps: Iterable[dict[str, Any]], rows: list[Row]) -> list[Row]:
    """The rows after the steps, in order; StepError when one cannot apply (the
    caller keeps the data as it was). Rows that change are marked `changed`;
    dropped rows are left out."""
    rows = [Row(r.scope, r.person, r.collection, r.id, copy.deepcopy(r.value), r.changed) for r in rows]
    for i, step in enumerate(steps):
        op = step["op"]
        if op == "rename_collection":
            taken = {(r.scope, r.person) for r in rows if r.collection == step["to"]}
            clash = next((r for r in rows if r.collection == step["from"] and (r.scope, r.person) in taken), None)
            if clash is not None:
                raise StepError(f"step {i + 1}: the collection {step['to']} already has records", clash)
            for r in rows:
                if r.collection == step["from"]:
                    r.collection, r.changed = step["to"], True
        elif op == "drop_collection":
            rows = [r for r in rows if r.collection != step["collection"]]
        else:
            for r in rows:
                if r.collection != step["collection"] or not isinstance(r.value, dict):
                    continue
                v = r.value
                if op == "rename_field":
                    if step["from"] in v:
                        if step["to"] in v:
                            raise StepError(
                                f"step {i + 1}: a record of {step['collection']} has both {step['from']} and "
                                f"{step['to']}",
                                r,
                            )
                        v[step["to"]] = v.pop(step["from"])
                        r.changed = True
                elif op == "set_default":
                    if v.get(step["field"]) is None:
                        v[step["field"]] = copy.deepcopy(step["value"])
                        r.changed = True
                elif op == "map_values":
                    cur = v.get(step["field"])
                    if isinstance(cur, str) and cur in step["map"]:
                        v[step["field"]] = step["map"][cur]
                        r.changed = True
                elif op == "drop_field":
                    if step["field"] in v:
                        del v[step["field"]]
                        r.changed = True
                if r.changed and len(json.dumps(v, ensure_ascii=False).encode()) > MAX_RECORD_BYTES:
                    raise StepError(
                        f"step {i + 1}: a record of {step['collection']} would pass the record size limit", r
                    )
    return rows
