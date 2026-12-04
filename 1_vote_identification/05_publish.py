"""Publish the verified release by Swissvotes anr.

Run in this folder: uv run --locked python 05_publish.py --version VERSION
Inputs: inventory, three stage records, optional dated review CSV and assessment manifest.
Outputs: versioned processed register and run-local release manifest and shortlist; conflicting versions refused. Dependencies: the shared 4_analysis uv project.
"""

# Publish one record per current ballot after the full agreement assessment. Keep inclusion and
# voting direction separate so an included ballot with disputed direction is still visible.
# The processed register serves later analyses. The run folder holds its shortlist and audit record.
import sys
from pathlib import Path

# Direct execution needs the analysis root on the import path for shared utilities.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import re

from utilities.vote_comparison import comparison_inputs, comparison_row, usage_summary
from utilities.vote_files import ROOT, digest, parser, read, rows, save, table, write


def publish(run, reviews, version, dest=None):
    """Validate the full run against its assessment and write the versioned register to dest or local processed data."""
    # Validate the version label before constructing release paths.
    if not re.fullmatch(r"[A-Za-z0-9_-]+", version):
        raise ValueError("Invalid release version")
    # 1. Read the full inventory and linked stage results, apply any dated reviews and rebuild one row per anr.
    inv, root, stages, decisions, ids = comparison_inputs(run, False, reviews)
    report = [comparison_row(vote, inv, stages, decisions) for vote in ids]
    # Hash the data and rebuilt rows exactly as the agreement script did.
    signature = digest([inv, stages, decisions, report])
    # 2. Locate the assessment for this decision set. Reviewed and model-only runs have separate manifests.
    manifest = (
        root / "agreement" / ("reviewed" if reviews else "model") / "manifest.json"
    )
    # Stop if the current rows or their inputs have changed since assessment. Reassessing records the new evidence.
    if read(manifest)["signature"] != signature:
        raise ValueError("Reassess the current decisions before publication")
    # Historical-only IDs belong in the agreement report. Publish only ballots in the current inventory.
    live = [r for r in report if r["coverage"] != "old_only"]
    # Require a settled shortlist decision and an explicit screen for every current ballot.
    # Every positive screen also needs a detailed verdict. An unresolved voting direction can remain blank.
    if any(
        r["new_main"] == ""
        or r["new_screen"] == ""
        or (r["new_screen"] == "True" and not r["new_detailed"])
        for r in live
    ):
        raise ValueError(
            "Outstanding decisions or unfinished detailed reviews. See agreement report."
        )
    # 3. Keep the identifiers, verdict, policy type, baseline, pro-haven side and review trail for each ballot.
    fields = (
        "anr",
        "date",
        "title",
        "new_decision",
        "new_type",
        "baseline",
        "new_final_side",
        "explanation",
        "reviewer",
        "review_date",
    )
    # Encode shortlist inclusion as 1 and all settled alternatives as 0. For later vote-share calculations,
    # encode pro-haven Yes as 1 and No as 0. A blank carries no usable direction.
    release = [
        {
            **{k: r[k] for k in fields},
            "shortlist": int(r["new_main"] == "True"),
            "prohaven_yes": {"YES": 1, "NO": 0}.get(r["new_final_side"], ""),
        }
        for r in live
    ]
    target = (dest or ROOT / "3_data/1_processed") / f"vote_register_{version}.csv"
    # If this version exists, compare every stored CSV row as text with the proposed release.
    # An identical export can be repeated. Changed contents require a new version.
    if target.exists() and rows(target) != [
        {k: str(v) for k, v in r.items()} for r in release
    ]:
        raise ValueError("This release version already exists with different contents")
    # 4. Write all current ballots to the processed register. Select its included rows for the run-local shortlist.
    table(target, release)
    chosen = [r for r in release if r["shortlist"]]
    out = root / "releases" / version
    # Write the included rows, or just the column names if the shortlist is empty, so the CSV remains readable.
    if chosen:
        table(out / "shortlist.csv", chosen)
    else:
        write(out / "shortlist.csv", ",".join(release[0]) + "\n")
    # Record the assessed fingerprint, total ballot count, shortlist count and model usage beside the shortlist.
    save(
        out / "manifest.json",
        {
            "signature": signature,
            "votes": len(release),
            "shortlisted": len(chosen),
            "usage": usage_summary(root),
        },
    )
    # Print the register path so downstream analyses can refer to this specific release.
    print(target)


if __name__ == "__main__":
    # Read the release version and optional review file, then publish the assessed sample.
    p = parser("Publish a versioned register after assessing agreement.")
    p.add_argument("--reviews", type=Path)
    p.add_argument("--version", required=True)
    args = p.parse_args()
    publish(args.run_dir, args.reviews, args.version)
