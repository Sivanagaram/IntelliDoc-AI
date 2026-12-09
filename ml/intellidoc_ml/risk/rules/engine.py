"""Declarative JSON rule DSL (no eval).

A rule definition is a dict:
    {"all"|"any": [cond, ...]  |  "not": cond,
     "evidence": [field_key, ...],          # optional: fields to attach as evidence
     "message": "template with {field_key} / {var:name} placeholders"}

A condition is either a nested combinator ({"all"|"any": [...]}, {"not": cond}) or a comparison:
    {"field": key | "expr": <expr>, "op": <op>, "value": <expr>, ...}

Expressions (``<expr>``):
    number | bool | null | string literal (in "value")         plain literals
    "key" (a bare string inside a function argument list)       field reference
    {"field": key}                                             field value (None if missing)
    {"var": name}       context variable: today, doc_type, text, ocr.min_page_confidence, ocr.mean_confidence,
                        entities.<LABEL>.count, org.<setting>
    {"sum": [e, ...]}   missing operands count as 0;  {"abs_diff": [a, b]};  {"mod": [a, b]};  {"mul": [a, b]}
    {"count": e}        len() of a list/set, or {"count": {"entities": LABEL}}
    {"days_between": [a, b]}   days from date a to date b
    {"lookup_history": {"fn": name, "args": [e, ...]}}   calls HistoryLookup.<fn> (whitelisted)
    {"today": true}
Operators: exists, missing, eq, ne, gt, gte, lt, lte, in, not_in, regex, not_regex, contains_any,
           not_contains_any, date_before, date_after, days_between (value: {"min": n, "max": n, "to": expr}).
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

COMBINATORS = {"all", "any", "not"}
OPS = {
    "exists",
    "missing",
    "eq",
    "ne",
    "gt",
    "gte",
    "lt",
    "lte",
    "in",
    "not_in",
    "regex",
    "not_regex",
    "contains_any",
    "not_contains_any",
    "date_before",
    "date_after",
    "days_between",
}
FUNCS = {"field", "var", "sum", "abs_diff", "mod", "mul", "count", "days_between", "lookup_history", "today"}
HISTORY_FNS = {"field_occurrences", "vendor_amount_stats", "vendor_bank_accounts", "numeric_history", "near_duplicates"}
MAX_DEPTH = 12
REGEX_MAX_LEN = 500


@dataclass
class EvalContext:
    fields: dict[str, Any]  # key -> value
    variables: dict[str, Any]
    history: Any = None
    text: str = ""
    matches: list[tuple[int, int]] = field(default_factory=list)  # regex hits in text (global offsets)
    related: list[str] = field(default_factory=list)  # related document ids from history
    cache: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------- validation
def validate_rule(definition: Any) -> list[str]:
    errors: list[str] = []
    if not isinstance(definition, dict):
        return ["definition must be an object"]
    roots = [k for k in definition if k in COMBINATORS]
    if len(roots) != 1:
        errors.append("definition must have exactly one of 'all', 'any', 'not' at the top level")
    for k in definition:
        if k not in COMBINATORS | {"evidence", "message"}:
            errors.append(f"unknown top-level key '{k}'")
    if "evidence" in definition and not (
        isinstance(definition["evidence"], list) and all(isinstance(e, str) for e in definition["evidence"])
    ):
        errors.append("'evidence' must be a list of field keys")
    if "message" in definition and not isinstance(definition["message"], str):
        errors.append("'message' must be a string")
    for k in roots:
        _validate_cond({k: definition[k]}, "$", errors, 0)
    return errors


def _validate_cond(c: Any, path: str, errors: list[str], depth: int) -> None:
    if depth > MAX_DEPTH:
        errors.append(f"{path}: nesting too deep")
        return
    if not isinstance(c, dict):
        errors.append(f"{path}: condition must be an object")
        return
    comb = [k for k in c if k in COMBINATORS]
    if comb:
        k = comb[0]
        if len(c) != 1:
            errors.append(f"{path}: combinator '{k}' must be the only key")
        if k == "not":
            _validate_cond(c[k], f"{path}.not", errors, depth + 1)
        elif not isinstance(c[k], list) or not c[k]:
            errors.append(f"{path}.{k}: must be a non-empty list")
        else:
            for i, sub in enumerate(c[k]):
                _validate_cond(sub, f"{path}.{k}[{i}]", errors, depth + 1)
        return
    op = c.get("op")
    if op not in OPS:
        errors.append(f"{path}: unknown or missing op {op!r}")
    has_field, has_expr = "field" in c, "expr" in c
    if has_field == has_expr:
        errors.append(f"{path}: exactly one of 'field' or 'expr' is required")
    if has_field and not isinstance(c["field"], str):
        errors.append(f"{path}.field: must be a string")
    if has_expr:
        _validate_expr(c["expr"], f"{path}.expr", errors, depth + 1)
    needs_value = op not in {"exists", "missing", "days_between"}
    if needs_value and "value" not in c:
        errors.append(f"{path}: op '{op}' requires 'value'")
    if "value" in c:
        _validate_expr(c["value"], f"{path}.value", errors, depth + 1, literal_strings=True)
    if op in {"regex", "not_regex"} and isinstance(c.get("value"), str):
        if len(c["value"]) > REGEX_MAX_LEN:
            errors.append(f"{path}.value: regex too long")
        try:
            re.compile(c["value"])
        except re.error as e:
            errors.append(f"{path}.value: invalid regex ({e})")
    if op == "days_between":
        v = c.get("value")
        if not isinstance(v, dict) or "to" not in v or not ({"min", "max"} & set(v)):
            errors.append(f"{path}: days_between needs value {{to, min|max}}")
    extra = set(c) - {"field", "expr", "op", "value", "flags", "description"}
    if extra:
        errors.append(f"{path}: unknown keys {sorted(extra)}")


def _validate_expr(e: Any, path: str, errors: list[str], depth: int, literal_strings: bool = False) -> None:
    if depth > MAX_DEPTH:
        errors.append(f"{path}: nesting too deep")
        return
    if e is None or isinstance(e, bool | int | float | str):
        return
    if isinstance(e, list):
        for i, x in enumerate(e):
            _validate_expr(x, f"{path}[{i}]", errors, depth + 1, literal_strings)
        return
    if not isinstance(e, dict):
        errors.append(f"{path}: invalid expression")
        return
    if len(e) != 1:
        if not ("to" in e and ({"min", "max"} & set(e))):
            errors.append(f"{path}: expression object must have exactly one function key")
        for k in ("to",):
            if k in e:
                _validate_expr(e[k], f"{path}.{k}", errors, depth + 1)
        return
    ((fn, arg),) = e.items()
    if fn not in FUNCS:
        errors.append(f"{path}: unknown function '{fn}'")
        return
    if fn == "lookup_history":
        if not isinstance(arg, dict) or arg.get("fn") not in HISTORY_FNS:
            errors.append(f"{path}: lookup_history.fn must be one of {sorted(HISTORY_FNS)}")
        else:
            _validate_expr(arg.get("args", []), f"{path}.args", errors, depth + 1)
    elif fn in {"sum", "abs_diff", "mod", "mul", "days_between"}:
        if not isinstance(arg, list):
            errors.append(f"{path}.{fn}: must be a list")
        else:
            if fn in {"abs_diff", "mod", "mul", "days_between"} and len(arg) != 2:
                errors.append(f"{path}.{fn}: needs exactly 2 operands")
            _validate_expr(arg, f"{path}.{fn}", errors, depth + 1)
    elif fn == "count":
        if isinstance(arg, dict) and "entities" in arg:
            if len(arg) != 1 or not isinstance(arg["entities"], str):
                errors.append(f"{path}.count: entities must be a label string")
        else:
            _validate_expr(arg, f"{path}.count", errors, depth + 1)
    elif fn in {"field", "var"} and not isinstance(arg, str):
        errors.append(f"{path}.{fn}: must be a string")


# ---------------------------------------------------------------------------- evaluation
def _to_date(v: Any) -> dt.date | None:
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    if isinstance(v, str):
        try:
            return dt.date.fromisoformat(v[:10])
        except ValueError:
            return None
    return None


def _num(v: Any) -> float | None:
    if isinstance(v, bool):
        return float(v)
    if isinstance(v, int | float):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.replace(",", ""))
        except ValueError:
            return None
    return None


def _norm_str(v: Any) -> str:
    return re.sub(r"\s+", "", str(v)).casefold()


def eval_expr(e: Any, ctx: EvalContext, field_ref_strings: bool = True) -> Any:
    if e is None or isinstance(e, bool | int | float):
        return e
    if isinstance(e, str):
        return ctx.fields.get(e) if field_ref_strings else e
    if isinstance(e, list):
        return [eval_expr(x, ctx, field_ref_strings) for x in e]
    if not isinstance(e, dict) or len(e) != 1:
        return None
    ((fn, arg),) = e.items()
    if fn == "field":
        return ctx.fields.get(arg)
    if fn == "var":
        return _var(str(arg), ctx)
    if fn == "today":
        return ctx.variables.get("today")
    if fn == "sum":
        vals = [_num(eval_expr(a, ctx)) for a in arg]
        return round(sum(v for v in vals if v is not None), 6)
    if fn in {"abs_diff", "mod", "mul"}:
        a, b = (_num(eval_expr(x, ctx)) for x in arg)
        if a is None or b is None:
            return None
        if fn == "abs_diff":
            return round(abs(a - b), 6)
        if fn == "mul":
            return a * b
        return round(a % b, 6) if b else None
    if fn == "days_between":
        da, db = (_to_date(eval_expr(x, ctx)) for x in arg)
        return (db - da).days if da and db else None
    if fn == "count":
        if isinstance(arg, dict) and "entities" in arg:
            return _var(f"entities.{arg['entities']}.count", ctx)
        v = eval_expr(arg, ctx)
        if v is None:
            return 0
        return len(v) if isinstance(v, list | set | tuple | dict) else 1
    if fn == "lookup_history":
        return _history(arg, ctx)
    return None


def _var(name: str, ctx: EvalContext) -> Any:
    if name == "text":
        return ctx.text
    if name.startswith("org."):
        return ctx.variables.get("org", {}).get(name[4:])
    return ctx.variables.get(name)


def _history(arg: dict[str, Any], ctx: EvalContext) -> Any:
    fn = arg.get("fn")
    if fn not in HISTORY_FNS or ctx.history is None:
        return None
    args = [
        eval_expr(a, ctx, field_ref_strings=False) if not isinstance(a, dict) else eval_expr(a, ctx)
        for a in arg.get("args", [])
    ]
    if any(a is None for a in args):
        return None
    key = f"{fn}:{args!r}"
    if key not in ctx.cache:
        try:
            res = getattr(ctx.history, fn)(*args)
        except Exception:  # history backend failure must not break scoring
            res = None
        if isinstance(res, set):
            res = sorted(res)
        ctx.cache[key] = res
        if fn == "field_occurrences" and res:
            ctx.related.extend(str(r) for r in res)
        if fn == "near_duplicates" and res:
            ctx.related.extend(str(r[0]) for r in res)
    return ctx.cache[key]


def _left(c: dict[str, Any], ctx: EvalContext) -> Any:
    if "field" in c:
        return ctx.fields.get(c["field"])
    return eval_expr(c["expr"], ctx)


def _value(c: dict[str, Any], ctx: EvalContext) -> Any:
    v = c.get("value")
    if isinstance(v, str) and c.get("op") in {"date_before", "date_after"} and v == "today":
        return ctx.variables.get("today")
    if isinstance(v, dict):
        return eval_expr(v, ctx)
    if isinstance(v, list):
        return [eval_expr(x, ctx) if isinstance(x, dict) else x for x in v]
    return v


def _text_regex(pattern: str, target: str, ctx: EvalContext, record: bool, flags: int) -> bool:
    found = False
    for m in re.finditer(pattern, target, flags):
        found = True
        if record:
            ctx.matches.append((m.start(), m.end()))
        if len(ctx.matches) > 20 or not record:
            break
    return found


def eval_cond(c: dict[str, Any], ctx: EvalContext) -> bool:
    if "all" in c:
        return all(eval_cond(x, ctx) for x in c["all"])
    if "any" in c:
        return any(eval_cond(x, ctx) for x in c["any"])
    if "not" in c:
        snapshot = len(ctx.matches)
        res = not eval_cond(c["not"], ctx)
        del ctx.matches[snapshot:]  # matches inside a negation are not evidence
        return res
    op = c["op"]
    left = _left(c, ctx)
    if op == "exists":
        return left is not None and left != "" and left != []
    if op == "missing":
        return left is None or left == "" or left == []
    right = _value(c, ctx)
    flags = re.IGNORECASE if "i" in str(c.get("flags", "i")) else 0
    is_text = c.get("expr") == {"var": "text"}
    if op in {"regex", "not_regex"}:
        if left is None:
            return op == "not_regex"
        hit = _text_regex(str(right), str(left), ctx, record=is_text and op == "regex", flags=flags)
        return hit if op == "regex" else not hit
    if op in {"contains_any", "not_contains_any"}:
        if left is None or right is None:
            return op == "not_contains_any"
        options = right if isinstance(right, list) else [right]
        if isinstance(left, list | set | tuple):
            hit = any(_norm_str(o) in {_norm_str(x) for x in left} for o in options)
        else:
            hit = any(
                _text_regex(re.escape(str(o)), str(left), ctx, record=is_text, flags=re.IGNORECASE)
                for o in options
                if o is not None
            )
        return hit if op == "contains_any" else not hit
    if op in {"in", "not_in"}:
        if left is None or right is None:
            return False
        pool = right if isinstance(right, list | set | tuple) else [right]
        hit = _norm_str(left) in {_norm_str(x) for x in pool}
        return hit if op == "in" else not hit
    if op in {"date_before", "date_after"}:
        a, b = _to_date(left), _to_date(right)
        if a is None or b is None:
            return False
        return a < b if op == "date_before" else a > b
    if op == "days_between":
        spec = c["value"]
        a, b = _to_date(left), _to_date(eval_expr(spec["to"], ctx))
        if a is None or b is None:
            return False
        d = (b - a).days
        return ("min" not in spec or d >= spec["min"]) and ("max" not in spec or d <= spec["max"])
    if op in {"eq", "ne"}:
        ln, rn = _num(left), _num(right)
        if ln is not None and rn is not None:
            eq = abs(ln - rn) < 1e-9
        else:
            eq = left is not None and right is not None and _norm_str(left) == _norm_str(right)
        return eq if op == "eq" else (left is not None and not eq)
    ln, rn = _num(left), _num(right)
    if ln is None or rn is None:
        return False
    cmp: dict[str, Callable[[float, float], bool]] = {
        "gt": lambda a, b: a > b,
        "gte": lambda a, b: a >= b,
        "lt": lambda a, b: a < b,
        "lte": lambda a, b: a <= b,
    }
    return cmp[op](ln, rn)


def evaluate(definition: dict[str, Any], ctx: EvalContext) -> bool:
    root = {k: definition[k] for k in definition if k in COMBINATORS}
    return eval_cond(root, ctx)


_PLACEHOLDER = re.compile(r"\{([a-zA-Z0-9_.:]+)\}")


def render_message(template: str, ctx: EvalContext) -> str:
    def rep(m: re.Match[str]) -> str:
        key = m.group(1)
        v = _var(key[4:], ctx) if key.startswith("var:") else ctx.fields.get(key)
        if v is None:
            return "n/a"
        if isinstance(v, float):
            return f"{v:,.2f}"
        return str(v)

    return _PLACEHOLDER.sub(rep, template)
