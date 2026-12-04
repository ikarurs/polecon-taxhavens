"""Screen decided federal ballots for plausible haven relevance.

Run in this folder: uv run --locked python 01_screen.py --config routes.groq-batch.json --dry-run
Inputs: one inventory row and source packet per anr, route configuration.
Outputs: cost estimate by default; --resume updates full/screen.json or pilot/screen.json and the local call cache. Dependencies: the shared 4_analysis uv project.
"""

# The screen asks whether a ballot could affect Switzerland's ability to attract foreign capital,
# firms or wealthy individuals. A plausible channel or genuine doubt sends it to the proposer.
# An explicit negative ends review. Missing evidence leaves the decision open.
import sys
from pathlib import Path

# Direct execution needs the analysis root on the import path for shared utilities.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import re

from filelock import FileLock
from pydantic import field_validator
from utilities.vote_files import ballot_sample, read
from utilities.vote_requests import (
    evidence_tasks,
    load_packet,
    resolve,
    save_stage,
    settings,
)
from utilities.vote_schemas import Record


class Screen(Record):
    # A positive flag sends a ballot to detailed review. The screening prompt explicitly sends uncertain cases forward.
    flag: bool
    rationale: str

    # Require a written reason alongside either flag so both inclusions and rejections can be inspected.
    @field_validator("rationale")
    @classmethod
    def substantive(cls, value):
        """Reject a blank screening rationale and return the supplied text."""
        # Treat whitespace alone as missing and reject that response during validation.
        if not value.strip():
            raise ValueError("Explain the screening decision")
        return value


def screen_sources(docs):
    # Legal text is the primary screen input. Stop booklet text at argument headings.
    """Select legal text and up to 6,000 characters of pre-argument booklet text; isolate shared booklets by using the ballot description."""
    if not docs.get("booklet"):
        # A combined ballot-day booklet has no reliably isolated neutral summary.
        return {k: v for k, v in docs.items() if k in ("legal", "description")}
    # Stop at the first recognized German heading for campaign arguments or the Federal Council's position.
    # If no heading matches, use the start of the booklet and apply the same length limit below.
    neutral = re.split(
        r"(?im)^\s*(?:die\s+)?(?:argumente\s+(?:des|der|von)|stellungnahme des bundesrates)",
        docs["booklet"],
        maxsplit=1,
    )[0]
    # Send the legal text in full and at most the first 6,000 characters of the selected booklet passage.
    return {"legal": docs["legal"], "booklet_summary": neutral[:6000]}


def screen(args, route, inv, root):
    """Use the selected route on the run's ballot sample; save screen decisions only on resume."""
    # 1. Select the frozen pilot or full inventory by Swissvotes anr.
    ids = ballot_sample(inv, args.pilot)
    # Screening starts the chain. There is no earlier model decision to attach to this stage.
    previous = {}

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
        # Select the short screening material. Attach only the vote ID, title and date as ballot metadata.
        packets[vote] = screen_sources(packet["sources"])
        extras[vote] = {"anr": vote, "title": packet["title"], "date": packet["date"]}

    # 3. Assemble evidence, then estimate or collect validated screen responses.
    accounting = {}
    # Combine the stage prompt, ballot metadata and sources. Oversized packets require passage extraction
    # before a ballot-level decision can be requested.
    tasks = evidence_tasks("screen", args, route, packets, extras, states, accounting)
    # Estimate the cost. With --resume, collect cached or live replies and validate the required fields.
    # A failed validation gets one repair attempt before the ballot remains pending.
    completed = resolve(
        tasks,
        Screen,
        route,
        args.run_dir.parent / "call_cache",
        args.resume,
        accounting,
    )

    # 4. On resume, record completed and pending ballots with the upstream fingerprint.
    if args.resume:
        # Save each ballot's status, the validated screen when available, and the identifiers of the inputs used.
        save_stage(
            root, "screen", inv, previous, route, accounting, states, tasks, completed
        )
    # Report the sample size and number of eligible requests.
    print(f"screen: {len(ids)} in scope, {len(tasks)} eligible calls")


if __name__ == "__main__":
    # Parse the route, read the frozen inventory and select a local output directory.
    args, route = settings("screen")
    # Read the inventory produced by preparation and choose the pilot or full results folder.
    inventory = read(args.run_dir / "inventory.json")
    root = args.run_dir / ("pilot" if args.pilot else "full")
    # Create that local folder if needed so stage results have a destination.
    root.mkdir(parents=True, exist_ok=True)
    # Acquire the run lock before processing so concurrent commands cannot submit the same work together.
    with FileLock(str(args.run_dir.parent / "vote-identification.lock")):
        screen(args, route, inventory, root)
