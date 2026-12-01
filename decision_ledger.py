"""Resolve an explicitly annotated decision without ranking mentions by recency."""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

LIMIT = 10_000
KINDS = {"decision", "revision", "proposal", "quotation", "observation"}
FIELDS = ("id", "repo", "scope", "key", "time", "kind", "value", "text")
TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])")


def clean(value, name):
    if not isinstance(value, str) or not value.strip() or value.strip() != value:
        raise ValueError(f"{name} must be a nonempty trimmed string")
    if any(0xD800 <= ord(c) <= 0xDFFF for c in value):
        raise ValueError(f"{name} contains an unpaired Unicode surrogate")
    return value


def moment(value):
    match = TIMESTAMP.fullmatch(value)
    if not match:
        raise ValueError("time must be YYYY-MM-DDTHH:MM:SS with optional 1–6 fractional digits and an explicit timezone (Z or ±HH:MM)")
    fraction, zone = match.groups()
    # Python 3.10 fromisoformat requires 3 or 6 fractional digits.
    return datetime.fromisoformat(value[:19] + (fraction.ljust(7, "0") if fraction else "")
                                  + ("+00:00" if zone == "Z" else zone))


def rows(raw):
    if not isinstance(raw, list) or len(raw) > LIMIT:
        raise ValueError(f"expected a JSON array of up to {LIMIT:,} passages")
    indexed = {}
    for i, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            raise ValueError(f"passage {i} must be an object")
        r = {k: clean(item.get(k), f"passage {i}.{k}") for k in FIELDS}
        if r["id"] in indexed:
            raise ValueError(f"duplicate passage ID: {r['id']}")
        if r["kind"] not in KINDS:
            raise ValueError(f"unknown passage kind: {r['kind']}")
        if r["kind"] == "revision":
            r["replaces"] = clean(item.get("replaces"), f"passage {i}.replaces")
            r["previous_value"] = clean(item.get("previous_value"), f"passage {i}.previous_value")
        r["_when"] = moment(r["time"])
        indexed[r["id"]] = r
    return indexed


def evidence(r):
    return {k: v for k, v in r.items() if not k.startswith("_")}


def resolve(raw, repo, scope, key):
    selector = tuple(clean(v, name) for v, name in zip((repo, scope, key), ("repo", "scope", "key")))
    indexed = rows(raw)

    def identity(r):
        return tuple(r[k] for k in ("repo", "scope", "key"))

    selected = sorted(
        (r for r in indexed.values() if identity(r) == selector), key=lambda r: (r["_when"], r["id"])
    )
    accepted, successors, previous = {}, {}, {}
    issues, ignored = [], []
    for r in selected:
        rid, kind = r["id"], r["kind"]
        if kind == "decision":
            accepted[rid] = r
        elif kind != "revision":
            ignored.append(evidence(r))
        else:
            ref = r["replaces"]
            old = indexed.get(ref)
            reason = None
            if old is None:
                reason = "missing predecessor"
            elif identity(old) != selector:
                reason = "predecessor belongs to a different repo, scope or key"
            elif old["_when"] >= r["_when"]:
                reason = "predecessor is not strictly older"
            elif ref not in accepted:
                reason = "predecessor is not an accepted decision"
            elif old["value"] != r["previous_value"]:
                reason = "previous value does not match predecessor"
            elif old["value"] == r["value"]:
                reason = "replacement does not change the value"
            if reason:
                issues.append({"reason": reason, "evidence": evidence(r)})
                continue
            accepted[rid] = r
            previous[rid] = ref
            branches = successors.setdefault(ref, [])
            if branches:
                issues.append({"reason": "competing revisions point to the same predecessor",
                               "evidence": evidence(r), "related_revision_ids": [branches[0], rid]})
            branches.append(rid)

    heads = [r for rid, r in accepted.items() if rid not in successors]
    status = "current" if len(heads) == 1 and not issues else "ambiguous" if heads or issues else "unknown"
    current = heads[0] if status == "current" else None
    lineage = []
    if current is not None:
        rid = current["id"]
        while rid in previous:
            old_id = previous[rid]
            lineage.append({"old": evidence(accepted[old_id]), "replacement": evidence(accepted[rid])})
            rid = old_id

    return {
        "repo": repo,
        "scope": scope,
        "key": key,
        "status": status,
        "current": evidence(current) if current else None,
        "candidates": [evidence(r) for r in heads],
        "revision_chain": list(reversed(lineage)),
        "ignored_mentions": ignored,
        "unresolved_revisions": issues,
    }


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key!r}")
        result[key] = value
    return result


def reject_nonfinite_constant(value):
    raise ValueError(f"nonstandard JSON constant: {value}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path, help="JSON array of annotated fetched passages")
    parser.add_argument("--repo", required=True)
    parser.add_argument("--scope", required=True)
    parser.add_argument("--key", required=True)
    parser.add_argument("--json", action="store_true", help="show machine-readable findings")
    args = parser.parse_args(argv)
    try:
        raw = json.loads(args.fixture.read_text(encoding="utf-8"), object_pairs_hook=unique_keys,
                         parse_constant=reject_nonfinite_constant)
        result = resolve(raw, args.repo, args.scope, args.key)
    except (OSError, ValueError, RecursionError) as exc:
        print(f"Invalid input: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"{result['repo']} / {result['scope']} / {result['key']}: {result['status'].upper()}")
        current = result["current"]
        if current:
            print(f"Current: {current['value']} [{current['id']}]")
        elif result["candidates"]:
            print("Candidates: " + ", ".join(f"{r['value']} [{r['id']}]" for r in result["candidates"]))
        for link in result["revision_chain"]:
            old, new = link["old"], link["replacement"]
            print(f"Superseded: {old['value']} [{old['id']}] -> {new['value']} [{new['id']}]")
            print(f"  {old['id']}: {old['text']}")
            print(f"  {new['id']}: {new['text']}")
        for issue in result["unresolved_revisions"]:
            print(f"Review [{issue['evidence']['id']}]: {issue['reason']}")
        for r in result["ignored_mentions"]:
            print(f"Ignored [{r['id']}] {r['kind']}: {r['value']}")
    return 0 if result["status"] == "current" else 1


if __name__ == "__main__":
    raise SystemExit(main())
