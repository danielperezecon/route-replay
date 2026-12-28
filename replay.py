"""Compare lead-routing policies on a synthetic, time-ordered event stream."""

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
MIN_SCORE = 70
MAX_AGE_H = 24
SLA_S = 60
RULES = {
    "open_deal": "Prioritize open deals",
    "shared": "Resolve shared domains",
    "expiry": "Review expired scores",
    "skip_low": "Skip low-score lookups",
}
POLICIES = {"baseline": "Score and domain", "guarded": "All four changes", **RULES}


def resolve_alias(domain, at_s, accounts, primary, aliases):
    """Return only evidence usable at intake, not the retrospective scenario."""
    eligible = [
        r for r in aliases
        if r["known_s"] <= at_s and r["valid_from_s"] <= at_s < r["valid_to_s"]
        and r["domain"] == domain and r["verified"] is True
        and isinstance(r.get("account_id"), str) and r["account_id"] in accounts
    ]
    if not eligible:
        return None
    targets = {r["account_id"] for r in eligible}
    identities = targets.union(primary)
    return {
        "domain": domain, "evidence_ids": sorted({r["evidence_id"] for r in eligible}),
        "alias_accounts": sorted(targets), "primary_accounts": primary,
        "account_id": next(iter(identities)) if len(identities) == 1 else None,
    }


def decision(event, accounts, policy, aliases=()):
    """Route using intake evidence. Labels enter only when replay scores the result."""
    if policy not in POLICIES:
        raise ValueError(f"Unknown policy {policy}")
    active = RULES if policy == "guarded" else {policy}
    credits, elapsed = 0, 1
    identity = None

    def outcome(route, reason):
        row = {"route": route, "reason": reason, "credits": credits, "elapsed_s": elapsed}
        if identity:
            row["identity"] = identity
        return row

    if event.get("suppressed", False):
        return outcome("SUPPRESS", "Suppression applies before any lookup.")

    matches = sorted(key for key, a in accounts.items() if a["domain"] == event["domain"])
    if aliases:
        identity = resolve_alias(event["domain"], event["at_s"], accounts, matches, aliases)
    if identity:
        if identity["account_id"] is None:
            reason = ("Verified aliases identify conflicting accounts."
                      if len(identity["alias_accounts"]) > 1 else
                      "Verified alias conflicts with a primary domain match.")
            return outcome("REVIEW", reason)
        matches = [identity["account_id"]]

    if "open_deal" in active and len(matches) == 1 and accounts[matches[0]].get("open_deal_owner"):
        owner = accounts[matches[0]]["open_deal_owner"]
        return outcome(owner, "The active deal takes priority over account ownership.")

    if "expiry" in active and event["score_age_h"] > MAX_AGE_H:
        return outcome("REVIEW", "The score is too old to act on.")
    if "skip_low" in active and not matches and event["score"] < MIN_SCORE:
        return outcome("NURTURE", "Low score and no exact match. Skip the paid lookup.")

    if not matches or ("shared" in active and len(matches) > 1):
        lookup = event["lookup"]
        credits = lookup["credits"]
        elapsed += lookup["delay_s"]
        if lookup["account"] is not None:
            account = accounts[lookup["account"]]
            owner = ("open_deal" in active and account.get("open_deal_owner")) or account["owner"]
            return outcome(owner, "Paid lookup identified the account.")
        if matches:
            return outcome("REVIEW", "Lookup could not distinguish the accounts.")

    if matches:
        reason = "First of multiple domain matches." if len(matches) > 1 else "Matched account owner."
        if identity:
            reason = "Verified alias identified the account. Use its owner."
        return outcome(accounts[matches[0]]["owner"], reason)
    if event["score"] >= MIN_SCORE:
        return outcome("BDR", "No account found. Score meets the sales threshold.")
    return outcome("NURTURE", "No account found. Score below the sales threshold.")


def decide(event, accounts, policy, aliases=()):
    """Keep the original four-value decision interface."""
    row = decision(event, accounts, policy, aliases)
    return row["route"], row["reason"], row["credits"], row["elapsed_s"]


def ordered_deliveries(events):
    """A retry can arrive later but cannot change the accepted payload."""
    seen = {}
    last_time = -1
    for event in events:
        event_id, time = event["event_id"], event["at_s"]
        if time < last_time:
            raise ValueError("Deliveries must be in time order")
        last_time = time
        payload = {k: v for k, v in event.items() if k != "at_s"}
        if event_id in seen:
            if payload != seen[event_id]:
                raise ValueError(f"Conflicting payloads for {event_id}")
            yield event, True
        else:
            seen[event_id] = payload
            yield event, False


def replay(data, expected, policy, aliases=()):
    rows = []
    for event, duplicate in ordered_deliveries(data["deliveries"]):
        event_id, time = event["event_id"], event["at_s"]
        if duplicate:
            result = {"route": "SKIP", "reason": "Event already accepted.", "credits": 0, "elapsed_s": 0}
            status = "duplicate"
        else:
            result = decision(event, data["accounts"], policy, aliases)
            if result["route"] == "REVIEW":
                status = "review"
            else:
                status = "correct_auto" if result["route"] == expected[event_id] else "wrong_auto"
        # Preserve the field order of the original report, including status just after route.
        route = result.pop("route")
        rows.append({
            "event_id": event_id, "at_s": time, "case": event["case"],
            "expected": expected[event_id], "route": route, "status": status,
            **result, "late": result["elapsed_s"] > SLA_S,
        })

    seen = {r["event_id"] for r in rows}
    if set(expected) != seen:
        raise ValueError("Expected labels must match the unique event IDs")
    summary = {"unique_events": len(seen), "duplicates_skipped": len(rows) - len(seen)}
    for status in ("correct_auto", "wrong_auto", "review"):
        key = "reviews" if status == "review" else status
        summary[key] = sum(row["status"] == status for row in rows)
    for key in ("credits", "late"):
        summary[key] = sum(row[key] for row in rows)
    summary["correct_on_time"] = sum(
        r["status"] == "correct_auto" and not r["late"] for r in rows
    )
    return {"id": policy, "label": POLICIES[policy], "summary": summary, "rows": rows}


def read_inputs():
    data = json.loads((HERE / "events.json").read_text(encoding="utf-8"))
    labels = json.loads((HERE / "expectations.json").read_text(encoding="utf-8"))
    return data, labels


def main():
    data, labels = read_inputs()
    policies = [replay(data, labels, policy) for policy in POLICIES]
    report = {"schema_version": 1, "synthetic": True, "sla_s": SLA_S, "policies": policies}
    (HERE / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Synthetic routing demo | {SLA_S}s simulated decision deadline")
    for policy in policies:
        print(f"\n{policy['label']}")
        for row in policy["rows"]:
            print("{event_id} {route:<9} {status:<13} {elapsed_s:>2}s  {reason}".format(**row))
        print("  ".join(f"{k}={v}" for k, v in policy["summary"].items()))
    print("\nWrote report.json beside replay.py")


if __name__ == "__main__":
    main()
