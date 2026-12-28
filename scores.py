"""Compare arrival order and calculation time for unowned fictional prospects."""
import json

from replay import HERE, MAX_AGE_H, MIN_SCORE


SOURCE, MODEL = "Intent feed", "Fit v1"
MAX_AGE_S = MAX_AGE_H * 3600
APPROACHES = {
    "receipt_age": "Last received + receipt age",
    "calculation_age": "Last received + calculation age",
    "newest": "Newest calculated eligible score",
}


def read_inputs():
    data = json.loads((HERE / "scores.json").read_text(encoding="utf-8"))
    if data["schema_version"] != 1 or data["synthetic"] is not True:
        raise ValueError("Expected version 1 fictional score evidence")
    labels = json.loads((HERE / "score_expectations.json").read_text(encoding="utf-8"))
    return data, labels


def _time(record, field):
    value = record.get(field)
    if type(value) is not int or value < 0:
        raise ValueError(f"Expected nonnegative integer seconds for {field}")
    return value


def _validate(record):
    for key in ("lead_id", "evidence_id", "source", "model"):
        if not isinstance(record.get(key), str) or not record[key].strip():
            raise ValueError(f"Missing score identifier: {key}")
    if _time(record, "computed_at") > _time(record, "observed_at"):
        raise ValueError("A score cannot arrive before it was computed")
    score = record.get("score")
    if score is not None and (type(score) is not int or not 0 <= score <= 100):
        raise ValueError("Expected an integer score from 0 to 100")


def _partition(lead, records):
    at = _time(lead, "decision_at")
    available, later = [], []
    for r in records:
        if r["lead_id"] != lead["lead_id"]:
            continue
        if _time(r, "observed_at") > at:
            later.append(r)
        else:
            # Valid chronology implies computed_at <= observed_at <= decision_at.
            _validate(r)
            available.append(r)
    return available, later


def select(available, approach):
    """Rank before testing age. A stale winner must not trigger a fallback."""
    by_id = {}
    for r in available:
        if by_id.setdefault(r["evidence_id"], r) != r:
            return [], {}, "Conflicting observations share an evidence ID."
    candidates, ignored = [], {}
    for key, r in sorted(by_id.items()):
        if (r["source"], r["model"]) != (SOURCE, MODEL):
            ignored[key] = "Different source or model."
        else:
            candidates.append(r)
    if not candidates:
        return [], ignored, "No applicable score had arrived."

    newest = approach == "newest"
    clock = "computed_at" if newest else "observed_at"
    latest = max(r[clock] for r in candidates)
    winners = []
    for r in candidates:
        if r[clock] == latest:
            winners.append(r)
        else:
            ignored[r["evidence_id"]] = "Computed earlier." if newest else "Arrived earlier."
    # IDs order the explanation only. Even equal values need an unambiguous actual age.
    if len({(r.get("score"), r["computed_at"]) for r in winners}) != 1:
        return [], ignored, "Tied observations disagree on score or calculation time."
    if winners[0].get("score") is None:
        return [], ignored, "The selected calculation has no score."
    return winners, ignored, None


def freshness(record, at, approach):
    actual = at - record["computed_at"]
    used = at - record["observed_at"] if approach == "receipt_age" else actual
    return {"actual_age_s": actual, "used_age_s": used, "fresh": used <= MAX_AGE_S}


def decision(lead, records, approach="newest"):
    available, _ = _partition(lead, records)
    return _route(lead, available, approach)


def _route(lead, available, approach):
    if approach not in APPROACHES:
        raise ValueError(f"Unknown scoring approach {approach}")
    if lead.get("suppressed"):
        return {"route": "SUPPRESS", "reason": "Suppression takes priority over scoring."}
    selected, ignored, issue = select(available, approach)
    if issue:
        return {"route": "REVIEW", "reason": issue, "selected_ids": [], "ignored": ignored}

    winner = selected[0]
    age = freshness(winner, lead["decision_at"], approach)
    if not age["fresh"]:
        route, reason = "REVIEW", f"Older than {MAX_AGE_H} hours."
    elif winner["score"] >= MIN_SCORE:
        route, reason = "BDR", f"Meets the threshold of {MIN_SCORE}."
    else:
        route, reason = "NURTURE", f"Below the threshold of {MIN_SCORE}."
    return {"route": route, "reason": reason, "score": winner["score"], **age,
            "selected_ids": [r["evidence_id"] for r in selected], "ignored": ignored}


def compare(data, labels):
    leads, records = data["leads"], data["records"]
    ids = {lead["lead_id"] for lead in leads}
    if len(ids) != len(leads) or ids != set(labels):
        raise ValueError("Expected one label per distinct prospect")
    rows = []
    for lead in leads:
        available, later = _partition(lead, records)
        # Only the retrospective export publishes (and validates) unobserved values.
        for record in later:
            _validate(record)
        decisions = {key: _route(lead, available, key) for key in APPROACHES}
        expected = labels[lead["lead_id"]]
        matches = {k: v["route"] == expected for k, v in decisions.items()}
        rows.append({**lead, "available": sorted(available, key=lambda r: r["observed_at"]),
                     "later": later, "decisions": decisions, "expected": expected, "matches": matches})
    approaches = [{"id": key, "label": label, "matches": sum(row["matches"][key] for row in rows)}
                  for key, label in APPROACHES.items()]
    return {"source": SOURCE, "model": MODEL, "min_score": MIN_SCORE, "max_age_s": MAX_AGE_S,
            "approaches": approaches, "rows": rows}
