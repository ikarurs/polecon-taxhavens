"""Assess historical agreement before publication.

Run in this folder: uv run --locked python 04_assess_agreement.py --pilot
Inputs: inventory, three stage records, optional dated review CSV.
Outputs: agreement report, vote table, usage and manifest under the run folder (replaced on rerun). Dependencies: the shared 4_analysis uv project.
"""

# Two historical questions matter here. Did the old models find the ballot broadly relevant?
# Did Enea retain it on the narrower ten-vote shortlist? Compare both with the new decisions.
# The agreement tables describe consistency across methods. They do not establish accuracy.
import sys
from pathlib import Path

# Direct execution needs the analysis root on the import path for shared utilities.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from collections import Counter

from utilities.vote_comparison import comparison_inputs, comparison_row, usage_summary
from utilities.vote_files import digest, parser, read, save, table, write


def summary(report):
    """Render comparable decisions from vote-level report rows into Markdown in memory."""
    # Compare shortlist membership only for IDs found in both inventories. Coverage changes are counted separately.
    matched = [r for r in report if r["coverage"] == "matched"]
    out = ["# Historical agreement", "", "## Main shortlist", ""]
    # For Enea's historical shortlist, list retained, removed and newly added ballots by ID and title.
    # Ballots outside both shortlists contribute to the agreement rate below.
    for label, a, b in (
        ("Retained", "True", "True"),
        ("Removed", "True", "False"),
        ("Added", "False", "True"),
    ):
        # Select the old/new membership pair and list the matching ballot IDs and titles.
        selected = [r for r in matched if r["old_main"] == a and r["new_main"] == b]
        out.extend(
            [
                f"**{label} ({len(selected)})**",
                "",
                *(f"- {r['anr']} {r['title']}" for r in selected),
                "",
            ]
        )
    # Count inventory coverage and decisions still pending.
    out += [
        "## Coverage",
        "",
        str(dict(Counter(r["coverage"] for r in report))),
        f"\nUnresolved new decisions: {sum(r['new_decision'] in ('pending', 'needs_human_review') for r in report)}",
        "",
    ]
    # Compare each decision on its own terms. The old broad relevance verdict and Enea's narrower
    # shortlist are separate comparisons. A vote can agree on membership and disagree on the pro-haven side.
    for title, old, new in (
        ("Main shortlist", "old_main", "new_main"),
        ("Screen flags", "old_screen", "new_screen"),
        ("Detailed relevance under changed definition", "old_judge_relevant", "judge"),
        ("Policy type", "old_type", "new_type"),
        ("Law-in-force side", "old_law_side", "new_law_side"),
        ("Forced-alternative side", "old_fallback_side", "new_fallback_side"),
        ("Final side", "old_final_side", "new_final_side"),
    ):
        # Tabulate observed, comparable pairs; exclude unresolved directions from the denominator.
        counts = Counter()
        for r in matched:
            a, b = r[old], r[new]
            # For detailed relevance, both sides need a verdict. Skip unfinished judgments, then map only
            # 'include' to True so the new categories can be compared with the old yes/no field.
            if new == "judge":
                if not r["new_detailed"] or b == "needs_human_review":
                    continue
                b = str(b == "include")
            # Each usable pair adds one ballot to an old-by-new cell. Blank values and new NA or unresolved
            # values stay out of this comparison's denominator. The string 'False' is a recorded decision.
            if a and b and b not in {"NA", "UNRESOLVED"}:
                counts[a, b] += 1
        # Sum cells and the diagonal to report agreement with its denominator.
        total = counts.total()
        same = sum(n for (a, b), n in counts.items() if a == b)
        # Show the equal pairs divided by all usable pairs, then print each observed cell so the reader
        # can see which disagreements account for the difference. Leave an empty denominator explicit.
        out.extend(
            [
                f"## {title}",
                "",
                f"Agreement {same}/{total}"
                + (f" ({same / total:.1%})" if total else " (no comparable decisions)"),
                "",
                "| Old | New | Votes |",
                "|---|---|---:|",
                *(f"| {a} | {b} | {n} |" for (a, b), n in sorted(counts.items())),
                "",
            ]
        )
    # Trace every historically broad candidate in this report to its new decision. Also list old
    # negative screens that received detailed coding, so those exceptions can be examined by ID.
    out.extend(
        [
            "## Historical broad candidates",
            "",
            "| Vote | Historical group | New decision |",
            "|---|---|---|",
            *(
                f"| {r['anr']} {r['title']} | {r['old_group']} | {r['new_decision']} |"
                for r in report
                if r["old_broad"] == "1"
            ),
            "",
            "## Historical screening exceptions",
            "",
            *(
                f"- {r['anr']} {r['title']}"
                for r in report
                if r["old_screen"] == "False" and r["old_detailed"]
            ),
        ]
    )
    # Join the report sections in order for the Markdown file written by assess().
    return "\n".join(out) + "\n"


def assess(run, pilot=False, reviews=None):
    """Build the pilot or full agreement report from run and optional reviews; replace report files and return rows."""
    # 1. Load the linked screen, proposal and judge files for the requested sample. Match decisions by anr.
    # A full report also keeps historical IDs absent from today's inventory to expose coverage changes.
    inv, root, stages, decisions, ids = comparison_inputs(run, pilot, reviews)
    report = [comparison_row(vote, inv, stages, decisions) for vote in ids]
    # Fingerprint the inputs and resulting rows together. Publication will reconstruct this same comparison.
    signature = digest([inv, stages, decisions, report])
    # 2. For reviewed results, verify the model-only report first.
    dest = root / "agreement" / ("reviewed" if reviews else "model")
    if reviews:
        # Rebuild the comparison without overrides. Require its fingerprint to match the saved model-only report
        # so a reviewer can distinguish model decisions from subsequent human changes.
        model_rows = [comparison_row(vote, inv, stages, {}) for vote in ids]
        model_hash = digest([inv, stages, {}, model_rows])
        if read(root / "agreement/model/manifest.json")["signature"] != model_hash:
            raise ValueError("Refresh model-only assessment first")
    # 3. Save the vote-by-vote evidence table, then write the readable membership lists and agreement tables.
    table(dest / "agreement_by_vote.csv", report)
    write(dest / "agreement_report.md", summary(report))
    # Save the assessment fingerprint for publication and aggregate recorded model usage for this sample.
    save(dest / "manifest.json", {"signature": signature})
    save(dest / "costs.json", usage_summary(root))
    # Print the report directory for the command-line user and return the ballot rows to callers.
    print(dest)
    return report


if __name__ == "__main__":
    # Read sample and review options, then assess that run.
    p = parser("Compare archived and new classification decisions.")
    p.add_argument("--pilot", action="store_true")
    p.add_argument("--reviews", type=Path)
    args = p.parse_args()
    assess(args.run_dir, args.pilot, args.reviews)
