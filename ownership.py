"""Compare three reconstructions of the same fictional ownership history."""
import json
from collections import defaultdict

from replay import HERE, ordered_deliveries, resolve_alias


APPROACHES = {
    "latest": "Latest snapshot",
    "effective": "Effective time only",
    "as_known": "As known at decision time",
}


def read_inputs():
    data = json.loads((HERE / "ownership.json").read_text(encoding="utf-8"))
    if data["schema_version"] != 1 or data["synthetic"] is not True:
        raise ValueError("Expected version 1 fictional ownership evidence")
    labels = json.loads((HERE / "ownership_expectations.json").read_text(encoding="utf-8"))
    return data, labels


def current_versions(records, account_id, at_s, approach):
    """Filter before comparing versions. A later observation cannot end an earlier one."""
    by_id = {}
    for r in records:
        if r["account_id"] != account_id or r["verified"] is not True:
            continue
        if approach == "as_known" and r["known_s"] > at_s:
            continue
        if approach != "latest" and r["effective_s"] > at_s:
            continue
        if by_id.setdefault(r["evidence_id"], r) != r:
            raise ValueError("An evidence ID cannot identify two versions")

    replaced = set()
    for r in by_id.values():
        if "corrects" in r:
            old = by_id.get(r["corrects"])
            if (not old or old["opportunity_id"] != r["opportunity_id"]
                    or old["effective_s"] != r["effective_s"] or old["known_s"] >= r["known_s"]):
                raise ValueError("A correction must name an earlier observation of the same change")
            replaced.add(r["corrects"])

    # A late stale observation must not displace a more recent effective change.
    groups = defaultdict(list)
    for key in sorted(by_id.keys() - replaced):
        r = by_id[key]
        groups[r["opportunity_id"]].append(r)
    # Do not publish retrospective annotations such as a derived validity end.
    fields = ("account_id", "opportunity_id", "status", "owner", "owner_eligible", "evidence_id",
              "verified", "source", "effective_s", "known_s", "corrects")
    current = []
    for versions in groups.values():
        effective = max(r["effective_s"] for r in versions)
        for r in versions:
            if r["effective_s"] == effective:
                current.append({k: r[k] for k in fields if k in r})
    return current


def resolve_owner(versions):
    states = defaultdict(set)
    for r in versions:
        owner = r.get("owner")
        eligible = isinstance(owner, str) and bool(owner.strip()) and r.get("owner_eligible", True) is True
        states[r["opportunity_id"]].add((r.get("status"), owner, eligible))

    account = states.pop(None, set())
    owners = set()
    for claims in states.values():
        if len(claims) != 1:
            return "REVIEW", "Conflicting versions of the same opportunity."
        (status, owner, eligible), = claims
        if status not in ("open", "closed"):
            return "REVIEW", "Opportunity status is unknown."
        if status == "open" and eligible:
            owners.add(owner)
    if len(owners) > 1:
        return "REVIEW", "Open opportunities have competing owners."
    if owners:
        return next(iter(owners)), "The only eligible open opportunity owner takes priority."
    if len(account) > 1:
        return "REVIEW", "Conflicting versions of account ownership."
    if account:
        (_, owner, eligible), = account
        if eligible:
            return owner, "No eligible open opportunity owner. Use the account owner."
    return "REVIEW", "No eligible opportunity or account owner."


def decision(event, data, approach="as_known"):
    if approach not in APPROACHES:
        raise ValueError(f"Unknown reconstruction {approach}")
    if event.get("suppressed"):
        return {"route": "SUPPRESS", "reason": "Suppression applies before identity or ownership."}

    # Hold identity fixed at intake to isolate the effect of the ownership clock.
    domain, at_s = event["domain"], event["at_s"]
    accounts = data["accounts"]
    primary = sorted(k for k, a in accounts.items() if a["domain"] == domain)
    identity = resolve_alias(domain, at_s, accounts, primary, data["aliases"])
    if identity:
        account_id = identity["account_id"]
    else:
        account_id = primary[0] if len(primary) == 1 else None
    if account_id is None:
        reason = "Conflicting account identities." if identity or primary else "No verified account match."
        return {"route": "REVIEW", "reason": reason, "identity": identity, "account_id": None}

    versions = current_versions(data["records"], account_id, at_s, approach)
    route, reason = resolve_owner(versions)
    return {"route": route, "reason": reason, "account_id": account_id,
            "identity": identity, "evidence": versions}


def evaluate(decisions, expected, at_s):
    known = decisions["as_known"]["route"]
    effective = decisions["effective"]["route"]
    latest = decisions["latest"]["route"]
    if known != expected:
        diagnosis = "Routing error"
        notes = ["The decision ignored the assignment justified by the evidence at arrival."]
    elif effective != expected:
        diagnosis = "Delayed information, not a routing error"
        notes = [f"{r['source']}: effective at {r['effective_s']} s, learned at {r['known_s']} s."
                 for r in decisions["effective"]["evidence"] if r["known_s"] > at_s]
    elif latest != expected:
        diagnosis = "Snapshot mismatch, not a routing error"
        notes = ["The two historical reconstructions agree."]
    else:
        diagnosis = "All three agree"
        notes = ["Neither delayed information nor the final snapshot changes this assignment."]
    if latest != effective:
        notes.extend(f"The snapshot uses a later change: {r['source']} at {r['effective_s']} s."
                     for r in decisions["latest"]["evidence"] if r["effective_s"] > at_s)
    return {
        "diagnosis": diagnosis, "explanation": " ".join(notes),
        "matches": {k: v["route"] == expected for k, v in decisions.items()},
        "logic_error": known != expected,
        "hindsight_disagreement": effective != expected,
        "snapshot_disagreement": latest != expected,
        "future_state_disagreement": latest != effective,
    }


def compare(data, labels):
    rows = []
    retries = []
    for event, duplicate in ordered_deliveries(data["deliveries"]):
        if duplicate:
            retries.append({"event_id": event["event_id"], "at_s": event["at_s"], "route": "SKIP"})
            continue
        decisions = {key: decision(event, data, key) for key in APPROACHES}
        expected = labels[event["event_id"]]
        rows.append({**event, "expected": expected, "decisions": decisions,
                     "evaluation": evaluate(decisions, expected, event["at_s"])})
    if set(labels) != {row["event_id"] for row in rows}:
        raise ValueError("Expected labels must match the unique event IDs")
    approaches = [{"id": key, "label": label,
                   "matches": sum(row["evaluation"]["matches"][key] for row in rows)}
                  for key, label in APPROACHES.items()]
    return {"approaches": approaches, "rows": rows, "retries": retries}
