"""Build one immutable source packet per decided Swissvotes ballot from 1981 through the cutoff.
Run in this folder: uv run --locked python 00_prepare.py --source-root PATH [--latest].
Reads the workbook, booklet index, public texts and archived decisions. Writes local packets,
inventory and coverage under --run-dir. Optional PDF retrieval caches extracted text.
Uses the shared analysis uv project. A changed inventory requires a new run directory."""

# One row represents one federal ballot, even when several proposals share a voting day.
# This step fixes the eligible ballots and their source texts before any model sees them.
# The archived labels travel in the inventory for pilot selection and later comparison.
import hashlib
import io
import random
import re
import sys
from datetime import date, datetime
from pathlib import Path

import httpx
import openpyxl
from pypdf import PdfReader

# Direct execution needs the analysis root on the import path for shared utilities.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from utilities.vote_files import (
    ARCHIVE,
    ROOT,
    digest,
    indexed,
    key,
    parser,
    read,
    rows,
    save,
    write,
)


def add_source(docs, paths, name, path, source):
    """Read a nonempty text file at path into docs[name] and record its path relative to source."""
    # Check that the candidate file exists, then read its text and trim surrounding whitespace.
    if path.is_file():
        content = path.read_text(encoding="utf-8-sig").strip()
        if content:
            # Keep a nonempty excerpt with its source-relative path so a reviewer can locate the original.
            docs[name] = content
            paths[name] = path.relative_to(source).as_posix()


def date_value(value):
    """Parse a Swissvotes date, datetime or supported date string; return None for an unrecognised value."""
    # Excel may supply a timestamp. Discard its time of day before comparing ballot dates.
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    # For text cells, try day.month.year first and ISO year-month-day second.
    # An unreadable date leaves the ballot outside the dated sample.
    for fmt in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(value), fmt).date()
        except ValueError:
            pass
    return None


def inventory(path, cutoff):
    """Read the DATA worksheet through cutoff; return decided federal ballots since 1981 indexed by anr."""
    # Open cached cell values read-only, read the header, and map each row to its column names.
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        stream = workbook["DATA"].values
        headers = next(stream)
        records = []
        for values in stream:
            # Pair each cell with its header so the sample rules below refer to Swissvotes field names.
            r = dict(zip(headers, values))
            # Read the vote date and convert the national percentage voting Yes to a number.
            # Skip rows without a numeric result, including ballots still awaiting a vote.
            day = date_value(r["datum"])
            try:
                yes = float(r["volkja-proz"])
            except (ValueError, TypeError):
                continue
            # Include both date boundaries and valid percentages from 0 to 100. Keep the archived
            # exclusion of legal form 5 so the two runs use the same rule on this field.
            if (
                day
                and date(1981, 1, 1) <= day <= cutoff
                and 0 <= yes <= 100
                and str(r["rechtsform"]) != "5"
            ):
                # Keep one ID, date and German title per ballot. Use the short title if the official title is empty.
                records.append(
                    {
                        "anr": key(r["anr"]),
                        "date": day.isoformat(),
                        "title": r["titel_off_d"] or r["titel_kurz_d"],
                    }
                )
        # Index the retained rows by canonical anr and reject duplicate vote IDs.
        return indexed(records)
    finally:
        # Release the workbook even if a malformed row interrupted the read.
        workbook.close()


def shortlist(path):
    """Read the November shortlist note and return the ten main and five domestic comparison IDs."""
    # Read the dated Markdown tables and normalize the vote numbers under each heading.
    sections = path.read_text(encoding="utf-8-sig").split("## ")

    def ids(heading):
        """Extract canonical vote IDs from the named Markdown table in the enclosing shortlist note."""
        # Find the named heading, read the numeric first column of its table, then normalize and sort the IDs.
        section = next(s for s in sections if s.startswith(heading))
        return sorted(
            key(v) for v in re.findall(r"^\|\s*(\d+)\s*\|", section, re.MULTILINE)
        )

    # Check both memberships against the archived ten-plus-five design.
    main, domestic = ids("Shortlist ("), ids("Dropped (")
    if len(main) != 10 or len(domestic) != 5:
        raise ValueError("Check the archived November shortlist format")
    return main, domestic


def prepare(args):
    """Use CLI input paths and cutoff to assemble ballot packets and write the requested inventory snapshot."""
    # 1. Resolve shared inputs and select the workbook to fingerprint.
    source = args.source_root.resolve()
    raw = source / "3_data/0_raw"
    books = raw / "abstimmungsbuechli"
    cache = source / "4_analysis/2_vote_classification/output/llm_classification_v3"
    workbook = args.workbook or raw / "voting_data/swiss votes.xlsx"
    if args.latest:
        url = "https://swissvotes.ch/page/dataset/swissvotes_dataset.xlsx"
        # Check the download and hash the exact bytes passed to the workbook reader.
        response = httpx.get(url, follow_redirects=True, timeout=90)
        response.raise_for_status()
        workbook = io.BytesIO(response.content)
        workbook_name = url
        workbook_hash = hashlib.sha256(response.content).hexdigest()
    else:
        workbook_name = workbook.name
        # Hash the supplied workbook for the run manifest.
        workbook_hash = hashlib.sha256(workbook.read_bytes()).hexdigest()
    # 2. Select decided ballots, then index document metadata and historical decisions by anr.
    inventory_rows = inventory(workbook, args.cutoff)
    if not inventory_rows:
        raise ValueError("Empty ballot inventory")
    # Index four tables by vote ID. The booklet index locates each ballot's texts. The historical register
    # supplies broad relevance. The screen and detailed results preserve the two old decision stages.
    ix = indexed(rows(books / "index.csv"))
    old = indexed(rows(ROOT / "3_data/1_processed/haven_classification.csv"))
    screens = indexed(rows(cache / "screen.csv"))
    detailed = indexed(rows(cache / "results_all.csv"))
    # Load the dated membership decision and independent reference cases.
    main, domestic = shortlist(ARCHIVE / "vote_shortlist.md")
    gold = indexed(rows(ARCHIVE / "gold_coding.csv"))
    # Build the pilot in three parts. Start with a stable list of ballots both old screeners rejected.
    rejects = sorted(
        k
        for k, r in screens.items()
        if r["screen_gptoss"] == r["screen_dsflash"] == "False"
    )
    # Collect every disagreement between the two old screeners to test difficult screening decisions.
    splits = {
        k for k, r in screens.items() if r["screen_gptoss"] != r["screen_dsflash"]
    }
    # Take all gold-coded cases and disagreements plus up to 30 double rejections drawn with seed 517.
    # Count overlaps once and retain only ballots eligible at this cutoff. This deliberately enriches difficult cases.
    pilot = sorted(
        set(inventory_rows)
        & (
            set(gold)
            | splits
            | set(random.Random(517).sample(rejects, min(30, len(rejects))))
        )
    )
    # 3. Assemble one source packet per ballot using its document index entry.
    meta = {}
    for vote, ballot in inventory_rows.items():
        # Look up the ballot's document label and whether it shares a booklet with another proposal.
        # Keep ballots with no index entry in the inventory so gaps remain visible.
        item = ix.get(vote, {})
        label = item.get("label", "")
        shared = item.get("booklet_text_shared_with", "")
        docs = {}
        paths = {}

        # Load legal text and booklet first, fill gaps from the cache, then add the ballot description.
        if label:
            add_source(
                docs,
                paths,
                "legal",
                books / "initiative_texts" / f"{label}.txt",
                source,
            )
            add_source(
                docs, paths, "booklet", books / "booklet_texts" / f"{label}.txt", source
            )
        # For each text still missing, try the previous classifier's saved copy for this exact anr.
        for kind in ("legal", "booklet"):
            if kind not in docs:
                add_source(
                    docs, paths, kind, cache / "texts" / f"{vote}_{kind}.txt", source
                )
        # Add the ballot-specific short description when available. The screen can use it for shared booklets.
        add_source(
            docs,
            paths,
            "description",
            cache / "sources" / f"{vote}_kurzbeschreibung.txt",
            source,
        )
        # Keep a shared booklet and its citation under a separate name. The screen must avoid attributing
        # text about another proposal on the same day to this ballot.
        if shared and "booklet" in docs:
            docs["shared_booklet"] = docs.pop("booklet")
            paths["shared_booklet"] = paths.pop("booklet")
        if not docs.get("legal") and docs.get("booklet"):
            # Recover the legal section between the booklet's explicit headings.
            embedded = re.search(
                r"(?ims)^Abstimmungstext\s*\n(.+?)^Die Abstimmungsfrage lautet",
                docs["booklet"],
            )
            if embedded:
                docs["legal"] = embedded[1].strip()
                paths["legal"] = paths["booklet"] + "#Abstimmungstext"
        # Fetch only absent documents when requested; cache PDF text and retain the source URL.
        for kind, filename, slot in (
            ("legal", "abstimmungstext-de.pdf", "legal"),
            ("booklet", "brochure-de.pdf", "shared_booklet"),
        ):
            # Try the public PDF only when requested and both the ordinary and fallback slots are empty.
            if not args.fetch_missing or docs.get(kind) or docs.get(slot):
                continue
            url = f"https://swissvotes.ch/vote/{vote}/{filename}"
            extracted = args.run_dir / "public_sources" / f"{vote}_{kind}.txt"
            # Reuse a local extraction if one exists. Otherwise fetch the URL and verify the response starts as a PDF.
            if not extracted.exists():
                response = httpx.get(url, follow_redirects=True, timeout=60)
                if response.status_code == 200 and response.content.startswith(b"%PDF"):
                    # Read the PDF in memory, extract each page in order and save the joined text under the run folder.
                    pdf = PdfReader(io.BytesIO(response.content))
                    write(
                        extracted,
                        "\n".join(page.extract_text() or "" for page in pdf.pages),
                    )
                # Treat a missing public file (404) as a coverage gap. Surface other HTTP errors.
                elif response.status_code != 404:
                    response.raise_for_status()
            # Attach the cached text to this ballot and record its public URL. Downloaded brochures use the shared slot.
            if extracted.exists():
                docs[slot] = extracted.read_text(encoding="utf-8").strip()
                paths[slot] = url
        # Read reviewed supplements in stable filename order; allow explicit legal or booklet replacements.
        supplement = args.supplements / vote if args.supplements else None
        if supplement and supplement.is_dir():
            for path in sorted(supplement.glob("*.txt")):
                name = (
                    path.stem
                    if path.stem in ("legal", "booklet")
                    else "supplement_" + path.stem
                )
                docs[name] = path.read_text(encoding="utf-8-sig").strip()
                paths[name] = f"supplements/{vote}/{path.name}"
        # Check for legal text and either kind of booklet. List each absent requirement by name
        # so the model stages can leave the ballot pending and a reviewer can find the gap.
        missing = [
            s
            for s in ("legal", "booklet")
            if not docs.get(s) and not (s == "booklet" and docs.get("shared_booklet"))
        ]
        # Bundle text, citations and missing items with the vote metadata. Hash the entire packet so
        # any later change to the evidence can be detected before a model sees it.
        packet = dict(
            **ballot, sources=docs, paths=paths, shared_booklet=shared, missing=missing
        )
        packet_hash = digest(packet)
        meta[vote] = dict(**ballot, packet=packet_hash, missing=missing)
        dest = args.run_dir / "packets" / f"{packet_hash}.json"
        # Write each distinct packet once. A preparation dry run skips packet and inventory writes.
        if not args.dry_run and not dest.exists():
            save(dest, packet)
    # 4. Freeze the inventory, sample and historical comparison inputs together.
    record = {
        "cutoff": args.cutoff.isoformat(),
        "workbook": workbook_name,
        "workbook_sha256": workbook_hash,
        "latest": max(r["date"] for r in meta.values()),
        "ballots": meta,
        "pilot": pilot,
        "historical": old,
        "screens": screens,
        "detailed": detailed,
        "main": main,
        "domestic": domestic,
    }
    dest = args.run_dir / "inventory.json"
    if not args.dry_run:
        # Check an existing snapshot before writing inventory and coverage counts.
        if dest.exists() and digest(read(dest)) != digest(record):
            raise ValueError("Input snapshot changed. Choose a new --run-dir.")
        # Save the inventory used by later stages. The coverage file lists new and absent IDs, missing texts
        # and the pilot size, so the sample can be checked before classification.
        save(dest, record)
        save(
            args.run_dir / "coverage.json",
            {
                "cutoff": record["cutoff"],
                "latest": record["latest"],
                "total": len(meta),
                "workbook": workbook_name,
                "workbook_sha256": workbook_hash,
                "added": sorted(set(meta) - set(old)),
                "old_missing": sorted(set(old) - set(meta)),
                "incomplete": {
                    k: v["missing"] for k, v in meta.items() if v["missing"]
                },
                "pilot_size": len(pilot),
                "pilot_seed": 517,
            },
        )
    # Report the cutoff coverage, unmatched votes, missing material and pilot size.
    print(
        f"{len(meta)} ballots through {record['latest']}, {len(set(meta) - set(old))} new, "
        f"{len(set(old) - set(meta))} old missing, {sum(bool(r['missing']) for r in meta.values())} incomplete, {len(pilot)} pilot"
    )


if __name__ == "__main__":
    # Read the run directory and source project. Choose one workbook override or use the source snapshot.
    p = parser(__doc__)
    p.add_argument("--source-root", type=Path, required=True)
    inputs = p.add_mutually_exclusive_group()
    inputs.add_argument(
        "--workbook",
        type=Path,
        help="Current Swissvotes DATA workbook; takes precedence over shared snapshot",
    )
    inputs.add_argument(
        "--latest",
        action="store_true",
        help="Read the current official Swissvotes DATA workbook over HTTPS",
    )
    # Accept reviewed ballot texts, the last eligible vote date and the dry-run switch.
    p.add_argument(
        "--supplements",
        type=Path,
        help="Reviewed per-ballot text folders, keyed by two-decimal anr",
    )
    p.add_argument("--cutoff", type=date.fromisoformat, default=date.today())
    p.add_argument("--dry-run", action="store_true")
    # Enable public PDF retrieval only on request. Its extracted-text cache can also be written during a dry run.
    p.add_argument(
        "--fetch-missing",
        action="store_true",
        help="Cache public Swissvotes brochure texts in the local run folder",
    )
    # Parse the options and build the frozen sample and its evidence packets.
    prepare(p.parse_args())
