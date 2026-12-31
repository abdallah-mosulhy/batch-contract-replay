"""Evaluate the same recorded candidate values against two local contracts."""

from __future__ import annotations

import heapq
import re
from collections import Counter, defaultdict
from itertools import islice
from typing import BinaryIO

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from referencing import Registry
from referencing.exceptions import Unresolvable
from referencing.jsonschema import DRAFT202012

from batch_decode import MAX_LINE, decode

DRAFT = "https://json-schema.org/draft/2020-12/schema"
MAX_BYTES = 256 * 1024 * 1024
MAX_ROWS = 50000
MAX_RULES = 256
MAX_ERRORS = 512


def validator(schema):
    """A registry without retrieval keeps validation offline, including nested refs."""

    def visit(resource):
        node = resource.contents
        if isinstance(node, dict):
            for key in ("$ref", "$dynamicRef", "$recursiveRef"):
                if key in node and not (
                    isinstance(node[key], str) and node[key].startswith("#")
                ):
                    raise ValueError("Only local fragment references are supported.")
            if "$schema" in node and node["$schema"] != DRAFT:
                raise ValueError("Use JSON Schema Draft 2020-12.")
            for child in resource.subresources():
                visit(child)

    try:
        Draft202012Validator.check_schema(schema)
        visit(DRAFT202012.create_resource(schema))
        return Draft202012Validator(schema, registry=Registry())
    except (SchemaError, ValueError, TypeError, RecursionError, re.error):
        raise ValueError("Invalid JSON Schema Draft 2020-12 contract.") from None


def _pointer(parts):
    return "".join("/" + str(p).replace("~", "~0").replace("/", "~1") for p in parts)


def _violations(check, value):
    try:
        errors = list(islice(check.iter_errors(value), MAX_ERRORS + 1))
        rules = {
            (str(e.validator or "false"), _pointer(e.absolute_schema_path)) for e in errors
        }
    except (
        Unresolvable,
        LookupError,
        AttributeError,
        ArithmeticError,
        ValueError,
        TypeError,
        RecursionError,
        re.error,
    ):
        raise ValueError(
            "Could not evaluate a schema. Check local references and rules."
        ) from None
    if len(errors) > MAX_ERRORS:
        raise ValueError("One row exceeded 512 validation failures. Narrow the schema.")
    return tuple(sorted(rules))


def review_cover(rows):
    """Greedy cover of candidate rule IDs. Prefer the lowest physical line on ties."""
    pending = {}
    incidence = defaultdict(list)
    for row in rows:
        if row["status"] != "regressed":
            continue
        n = row["line"]
        pending[n] = set(row["after"])
        for rule in pending[n]:
            incidence[rule].append(n)
    heap = [(-len(ids), line) for line, ids in pending.items()]
    heapq.heapify(heap)
    picks = []
    while heap:
        priority, line = heapq.heappop(heap)
        remaining = pending[line]
        if not remaining:
            continue
        # Counts only decrease. Refresh stale upper bounds on demand.
        if -priority != len(remaining):
            heapq.heappush(heap, (-len(remaining), line))
            continue
        chosen = sorted(remaining)
        picks.append({"line": line, "new_rules": chosen})
        for rule in chosen:
            for n in incidence.pop(rule):
                pending[n].discard(rule)
    return picks


def replay(stream: BinaryIO, before, after, *, hide_paths: bool = False):
    """Use one binary JSONL stream for a single expected output contract family."""
    checks = validator(before), validator(after)
    counts = Counter()
    evidence = []
    number = 0
    size = 0
    while True:
        raw = stream.readline(MAX_LINE + 1)
        if not raw:
            break
        number += 1
        size += len(raw)
        if size > MAX_BYTES:
            raise ValueError("Batch file exceeds 256 MiB.")
        if len(raw) > MAX_LINE:
            raise ValueError(f"Line {number} exceeds 8 MiB.")
        if not raw.strip():
            continue
        if len(evidence) >= MAX_ROWS:
            raise ValueError("Use at most 50,000 nonblank records.")
        record = decode(number, raw)
        if record.custom_id is not None:
            counts[record.custom_id] += 1
        a = b = ()
        if record.status == "ready":
            a, b = (_violations(check, record.value) for check in checks)
        evidence.append((number, record.status, record.custom_id, a, b))
    if not evidence:
        raise ValueError("Provide at least one nonblank record.")
    ids = [{}, {}]
    catalog = [[], []]

    def label(side, violations):
        result = []
        for rule in violations:
            if rule not in ids[side]:
                index = len(ids[side]) + 1
                if index > MAX_RULES:
                    raise ValueError("More than 256 distinct failing rules. Narrow the schema.")
                ids[side][rule] = index
                catalog[side].append(
                    {
                        "id": index,
                        "keyword": rule[0],
                        "schema_pointer": None if hide_paths else rule[1],
                    }
                )
            result.append(ids[side][rule])
        return sorted(result)

    results = []
    for line, status, key, a, b in evidence:
        if key is not None and counts[key] > 1:
            status = "duplicate_id"
            a = b = ()
        elif status == "ready":
            if a:
                status = "still_invalid" if b else "recovered"
            else:
                status = "regressed" if b else "kept"
        results.append(
            {
                "line": line,
                "status": status,
                "before": label(0, a),
                "after": label(1, b),
            }
        )
    totals = Counter(row["status"] for row in results)
    compared = sum(totals[k] for k in ("kept", "regressed", "recovered", "still_invalid"))
    hits = Counter()
    for row in results:
        if row["status"] == "regressed":
            for i in row["after"]:
                hits[i] += 1
    return {
        "version": 1,
        "paths_hidden": hide_paths,
        "records": len(results),
        "compared": compared,
        "excluded": len(results) - compared,
        "counts": dict(sorted(totals.items())),
        "before_rules": catalog[0],
        "after_rules": catalog[1],
        "regression_counts": {str(k): v for k, v in sorted(hits.items())},
        "review": review_cover(results),
        "rows": results,
    }
