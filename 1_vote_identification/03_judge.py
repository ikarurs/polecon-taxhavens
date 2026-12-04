"""Judge every completed proposal against its original sources.

Run in this folder: uv run --locked python 03_judge.py --config routes.groq-batch.json --dry-run
Inputs: one inventory row and source packet per anr, route configuration, propose.json.
Outputs: cost estimate by default; --resume updates full/judge.json or pilot/judge.json and the local call cache. Dependencies: the shared 4_analysis uv project.
"""

# The judge sees the proposal and the underlying sources. It checks the proposed international
# channel and the alternative voters faced, then records its own verdict and why it agrees or revises.
# The agreement script reads this verdict alongside the historical and any later human decisions.
import sys
from pathlib import Path

# Direct execution needs the analysis root on the import path for shared utilities.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from filelock import FileLock
from pydantic import field_validator
from utilities.vote_files import ballot_sample, digest, read
from utilities.vote_requests import (
    evidence_tasks,
    load_packet,
    resolve,
    save_stage,
    settings,
)
from utilities.vote_schemas import Decision


class Judgment(Decision):
    # The judge supplies all decision fields plus a written assessment of the proposer's reasoning.
    assessment_of_proposal: str

    # Validate that assessment whenever a model response is parsed.
    @field_validator("assessment_of_proposal")
    @classmethod
    def assess(cls, value):
        """Reject an empty assessment and return the judge's explanation."""
        # A whitespace-only answer cannot explain which claims the judge accepts or revises.
        if not value.strip():
            raise ValueError("Explain agreement or disagreement with the proposer")
        return value


def judge(args, route, inv, root):
    """Use the selected route on the run's ballot sample; save judge decisions only on resume."""
    # 1. Select the frozen pilot or full inventory by Swissvotes anr.
    ids = ballot_sample(inv, args.pilot)
    prior_file = root / "propose.json"
    # Before upstream results exist, dry runs forecast costs on archived candidates and new ballots.
    forecast = not args.resume and not prior_file.exists()
    previous = {} if forecast else read(prior_file)
    if forecast:
        print("Cost forecast using historical detailed cases and new ballots.")
    # Verify the proposal file was built from this inventory before using any of its decisions.
    if previous and previous["inventory"] != digest(inv):
        raise ValueError("Stale upstream inventory")

    # 2. Verify each source packet and record missing material before preparing requests.
    packets, extras, states = {}, {}, {}
    for vote in ids:
        # Read this ballot's packet and verify it matches the copy frozen during preparation.
        packet = load_packet(args.run_dir, inv, vote)
        # If required texts are missing, list them and leave the ballot pending. Skip its model request.
        if packet["missing"]:
            states[vote] = {
                "status": "pending",
                "reason": "Missing ballot-specific " + ", ".join(packet["missing"]),
            }
            continue
        # For a forecast, count historical detailed cases and new ballots as likely requests.
        if forecast and vote in inv["historical"] and vote not in inv["detailed"]:
            continue
        # Find this ballot's proposal. An absent entry is treated as unfinished below.
        parent = previous.get("records", {}).get(vote, {})
        # Carry an earlier screening exclusion forward. There is no proposal for the judge to assess.
        if not forecast and parent.get("status") == "screened_out":
            states[vote] = {"status": "screened_out"}
            continue
        # Leave this ballot pending until the proposer has returned a validated decision.
        if not forecast and parent.get("status") != "done":
            states[vote] = {"status": "pending", "reason": "Upstream decision pending"}
            continue
        # Give the judge the same source packet and identifying metadata so it can check the proposer's claims.
        packets[vote] = packet["sources"]
        extras[vote] = {"anr": vote, "title": packet["title"], "date": packet["date"]}
        # In a real review, attach the actual proposal. For advance pricing, use 1,800 placeholder characters
        # to approximate its input length. That placeholder is used only in a cost forecast.
        extras[vote]["proposal"] = (
            {"estimated_proposal": "x" * 1800} if forecast else parent["value"]
        )

    # 3. Assemble evidence, then estimate or collect validated judge responses.
    accounting = {}
    # Combine the stage prompt, ballot metadata and sources. Oversized packets require passage extraction
    # before a ballot-level decision can be requested.
    tasks = evidence_tasks("judge", args, route, packets, extras, states, accounting)
    # Estimate the cost. With --resume, collect cached or live replies and validate the required fields.
    # A failed validation gets one repair attempt before the ballot remains pending.
    completed = resolve(
        tasks,
        Judgment,
        route,
        args.run_dir.parent / "call_cache",
        args.resume,
        accounting,
    )

    # 4. On resume, record completed and pending ballots with the upstream fingerprint.
    if args.resume:
        # Save each ballot's status, the validated judgment when available, and the identifiers of the inputs used.
        save_stage(
            root, "judge", inv, previous, route, accounting, states, tasks, completed
        )
    # Report the sample size and number of eligible requests.
    print(f"judge: {len(ids)} in scope, {len(tasks)} eligible calls")


if __name__ == "__main__":
    # Parse the route, read the frozen inventory and select a local output directory.
    args, route = settings("judge")
    # Read the inventory produced by preparation and choose the pilot or full results folder.
    inventory = read(args.run_dir / "inventory.json")
    root = args.run_dir / ("pilot" if args.pilot else "full")
    # Create that local folder if needed so stage results have a destination.
    root.mkdir(parents=True, exist_ok=True)
    # Acquire the run lock before processing so concurrent commands cannot submit the same work together.
    with FileLock(str(args.run_dir.parent / "vote-identification.lock")):
        judge(args, route, inventory, root)
