"""Join historical, model and human decisions for assessment and publication.
Steps 04 and 05 call these definitions with a frozen run and optional review CSV.
Reads run artifacts and returns comparison rows and costs in memory."""

from datetime import date

from .vote_files import ballot_sample, digest, indexed, read, rows


def comparison_inputs(run, pilot, reviews):
    """Read stages and optional reviewer decisions; return inventory, output root, stage records, reviews and comparison IDs.
    Used by:
      4_analysis/1_vote_identification/04_assess_agreement.py: assess
      4_analysis/1_vote_identification/05_publish.py: publish"""
    # Load the frozen run, verify the stage chain, then index optional human reviews by anr.
    inv = read(run / "inventory.json")
    root = run / ("pilot" if pilot else "full")
    stages, previous = {}, {}
    for stage in ("screen", "propose", "judge"):
        # Load once and verify the inventory and preceding ledger before using its rows.
        current = read(root / f"{stage}.json")
        if current["inventory"] != digest(inv) or current["parent"] != digest(previous):
            raise ValueError(
                f"{stage} is stale. Resume the stages in dependency order."
            )
        stages[stage] = previous = current
    ids = set(ballot_sample(inv, pilot))
    decisions = indexed(rows(reviews)) if reviews else {}
    # Reject out-of-sample reviews. Include old-only IDs when comparing the full inventories.
    if set(decisions) - ids:
        raise ValueError("Review includes a vote outside this run")
    return (
        inv,
        root,
        stages,
        decisions,
        sorted(ids if pilot else ids | set(inv["historical"]), key=float),
    )


def comparison_row(k, inv, stages, decisions):
    """Build the historical, model and reviewed comparison for vote k from the supplied indexed records.
    Used by:
      4_analysis/1_vote_identification/04_assess_agreement.py: assess
      4_analysis/1_vote_identification/05_publish.py: publish"""
    # Join archived screen and judge records and retrieve the three new decisions by the same ID.
    h = inv["historical"].get(k, {})
    b = inv["ballots"].get(k, {})
    hist = inv["detailed"].get(k, {})
    os = inv["screens"].get(k, {})
    s, p, j = (stages[n]["records"].get(k, {}) for n in ("screen", "propose", "judge"))
    # Translate a completed negative screen to exclusion and keep pending judgments unresolved.
    model = j.get("value", {})
    status = j.get("status", "missing")
    verdict = model.get(
        "decision", "exclude" if status == "screened_out" else "pending"
    )
    side = (
        model.get("law_side", "")
        if model.get("baseline") == "law_in_force"
        else model.get("fallback_side", "")
        if model.get("baseline") == "forced_alternative"
        else ""
    )
    # Validate the reviewer, date, decision and paired side/baseline before applying an override.
    reviewer = decisions.get(k, {})
    final = reviewer.get("decision", verdict)
    if reviewer:
        if not all(
            reviewer.get(col, "").strip()
            for col in ("reviewer", "reason", "date", "decision")
        ):
            raise ValueError(f"Incomplete review {k}")
        date.fromisoformat(reviewer["date"])
        if final not in {
            "include",
            "exclude",
            "domestic_comparison",
            "needs_human_review",
        }:
            raise ValueError(f"Invalid decision {k}")
        if reviewer.get("side") and reviewer["side"] not in {
            "YES",
            "NO",
            "UNRESOLVED",
        }:
            raise ValueError(f"Invalid side {k}")
        if reviewer.get("baseline") and reviewer["baseline"] not in {
            "law_in_force",
            "forced_alternative",
            "unresolved",
        }:
            raise ValueError(f"Invalid baseline {k}")
        if bool(reviewer.get("side")) != bool(reviewer.get("baseline")):
            raise ValueError(f"Review side and baseline must be supplied together: {k}")
    final_side = (
        (reviewer.get("side") or side or "UNRESOLVED") if final == "include" else ""
    )
    # Retain historical, model and human fields separately, including unmatched and unavailable values.
    r = {
        "anr": k,
        "date": b.get("date", h.get("date", "")),
        "title": b.get("title", h.get("title_de", "")),
        "coverage": "matched" if h and b else "new_only" if b else "old_only",
        "old_screen": os.get("screen_pass", ""),
        "new_screen": str(s.get("value", {}).get("flag", "")),
        "old_detailed": int(bool(hist)),
        "new_detailed": int(bool(model)),
        "old_judge_relevant": hist.get("FINAL_relevant", ""),
        "old_broad": h.get("relevant", ""),
        "old_group": (
            "main"
            if k in inv["main"]
            else "domestic_comparison"
            if k in inv["domestic"]
            else "other_exclusion"
            if h.get("relevant") == "1"
            else "outside_broad"
        )
        if h
        else "",
        "old_main": str(k in inv["main"]) if h else "",
        "proposer": p.get("value", {}).get("decision", ""),
        "judge": verdict if b else "",
        "new_decision": final if b else "",
        "new_main": str(final == "include")
        if b and final not in {"pending", "needs_human_review"}
        else "",
        "old_type": h.get("haven_type", ""),
        "new_type": model.get("policy_type", ""),
        "old_law_side": h.get("prohaven_side_lawinforce", ""),
        "new_law_side": model.get("law_side", ""),
        "old_fallback_side": h.get("prohaven_side_alt", ""),
        "new_fallback_side": model.get("fallback_side", ""),
        "old_final_side": h.get("prohaven_side", ""),
        "new_final_side": final_side,
        "old_override": h.get("manual_override", ""),
        "baseline": reviewer.get("baseline") or model.get("baseline", ""),
        "old_pressure": h.get("external_pressure", ""),
        "explanation": reviewer.get("reason")
        or model.get("rationale")
        or j.get("reason")
        or s.get("value", {}).get("rationale", ""),
        "reviewer": reviewer.get("reviewer", ""),
        "review_date": reviewer.get("date", ""),
        "review_status": status,
    }
    # Identify the first observed divergence in pipeline order.
    r["first_difference"] = next(
        (
            label
            for label, a, z in (
                ("coverage", r["coverage"], "matched"),
                ("screen", r["old_screen"], r["new_screen"]),
                ("detailed_review", r["old_detailed"], r["new_detailed"]),
                (
                    "broad_to_narrow",
                    r["old_judge_relevant"],
                    str(verdict == "include") if model else "",
                ),
                ("main_sample", r["old_main"], r["new_main"]),
                ("final_direction", r["old_final_side"], final_side),
            )
            if a != "" and z != "" and a != z
        ),
        "",
    )
    return r


def usage_summary(root):
    """Read the three stage ledgers under root and return response counts and estimated costs per stage.
    Used by:
      4_analysis/1_vote_identification/04_assess_agreement.py: assess
      4_analysis/1_vote_identification/05_publish.py: publish"""
    stats = {}
    for stage in ("screen", "propose", "judge"):
        # Sum available response costs by stage and count missing prices separately.
        stage_data = read(root / f"{stage}.json")
        usage = stage_data.get("usage", {}).values()
        stats[stage] = {
            "records": len(stage_data["records"]),
            "responses": len(usage),
            "estimated_usd": sum(x["cost_usd"] or 0 for x in usage),
            "unpriced": sum(x["cost_usd"] is None for x in usage),
        }
    return stats
