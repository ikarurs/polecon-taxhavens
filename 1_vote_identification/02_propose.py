"""Propose a classification for every positively screened ballot.

Run in this folder: uv run --locked python 02_propose.py --config routes.groq-batch.json --dry-run
Inputs: one inventory row and source packet per anr, route configuration, screen.json.
Outputs: cost estimate by default; --resume updates full/propose.json or pilot/propose.json and the local call cache. Dependencies: the shared 4_analysis uv project.
"""

# The proposer asks what the ballot would change and whether that change has a primary international
# haven channel. It cites the text, considers domestic explanations and records which voting side
# favours haven status under each applicable baseline. The judge receives this preliminary decision.
import sys
from pathlib import Path

# Direct execution needs the analysis root on the import path for shared utilities.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from filelock import FileLock
from utilities.vote_files import ballot_sample, digest, read
from utilities.vote_requests import (
    evidence_tasks,
    load_packet,
    resolve,
    save_stage,
    settings,
)
from utilities.vote_schemas import Decision


def propose(args, route, inv, root):
    """Use the selected route on the run's ballot sample; save propose decisions only on resume."""
    # 1. Select the frozen pilot or full inventory by Swissvotes anr.
    ids = ballot_sample(inv, args.pilot)
    prior_file = root / "screen.json"
    # Before upstream results exist, dry runs forecast costs on archived candidates and new ballots.
    forecast = not args.resume and not prior_file.exists()
    previous = {} if forecast else read(prior_file)
    if forecast:
        print("Cost forecast using historical detailed cases and new ballots.")
    # Check the screen belongs to this exact inventory. Mixing runs could silently attach a decision to changed evidence.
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
        # For a forecast, count historically reviewed and newly observed ballots as likely requests.
        if forecast and vote in inv["historical"] and vote not in inv["detailed"]:
            continue
        # Look up this ballot's screen by ID. A missing entry leaves its eligibility undecided.
        parent = previous.get("records", {}).get(vote, {})
        # An explicit false flag ends detailed review. Carry that exclusion into the stage record.
        if not forecast and parent.get("value", {}).get("flag") is False:
            states[vote] = {"status": "screened_out"}
            continue
        # Leave an unfinished or absent screen pending. It may become eligible when the screen is resumed.
        if not forecast and parent.get("status") != "done":
            states[vote] = {"status": "pending", "reason": "Upstream decision pending"}
            continue
        # For a completed positive screen, supply all indexed sources and identify the ballot by ID, title and date.
        # The proposer weighs the international channel, domestic alternatives and contrary evidence.
        packets[vote] = packet["sources"]
        extras[vote] = {"anr": vote, "title": packet["title"], "date": packet["date"]}

    # 3. Assemble evidence, then estimate or collect validated propose responses.
    accounting = {}
    # Combine the stage prompt, ballot metadata and sources. Oversized packets require passage extraction
    # before a ballot-level decision can be requested.
    tasks = evidence_tasks("propose", args, route, packets, extras, states, accounting)
    # Estimate the cost. With --resume, collect cached or live replies and validate the required fields.
    # A failed validation gets one repair attempt before the ballot remains pending.
    completed = resolve(
        tasks,
        Decision,
        route,
        args.run_dir.parent / "call_cache",
        args.resume,
        accounting,
    )

    # 4. On resume, record completed and pending ballots with the upstream fingerprint.
    if args.resume:
        # Save each ballot's status, the validated proposal when available, and the identifiers of the inputs used.
        save_stage(
            root, "propose", inv, previous, route, accounting, states, tasks, completed
        )
    # Report the sample size and number of eligible requests.
    print(f"propose: {len(ids)} in scope, {len(tasks)} eligible calls")


if __name__ == "__main__":
    # Parse the route, read the frozen inventory and select a local output directory.
    args, route = settings("propose")
    # Read the inventory produced by preparation and choose the pilot or full results folder.
    inventory = read(args.run_dir / "inventory.json")
    root = args.run_dir / ("pilot" if args.pilot else "full")
    # Create that local folder if needed so stage results have a destination.
    root.mkdir(parents=True, exist_ok=True)
    # Acquire the run lock before processing so concurrent commands cannot submit the same work together.
    with FileLock(str(args.run_dir.parent / "vote-identification.lock")):
        propose(args, route, inventory, root)
