"""Step 3: audit retrieval consistency without exporting Swissdox records.

Run from 4_analysis/: uv run --locked python 3_newspapers/03_audit.py
  --full PATH_1980.tsv.xz --recent PATH_2010.tsv.xz
Inputs: the two restricted extracts and the tracked query specifications.
Dependencies: Python standard library and the shared Swissdox TSV reader.
Output: aggregate quality_audit.md in 3_newspapers/output/; overwrites only
that file. No article text, headlines, source names or IDs are printed or
written. Unit: one returned publication. The two jobs ran on 2026-12-14;
the 2010 window should be a subset of the 1980 window.
"""

import argparse
import html
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import date
from pathlib import Path

# Direct execution needs the analysis root on the import path for the reader.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from utilities.swissdox_tsv import iter_swissdox_rows


HERE = Path(__file__).resolve().parent
OUTPUT = HERE / "output" / "quality_audit.md"
FIELDS = {"id", "pubtime", "language", "content"}
TERMS = ("Steuerparadies", "Steuerparadiese", "Steueroase", "Steueroasen",
         "paradis fiscal", "paradis fiscaux", "paradiso fiscale", "paradisi fiscali")
LANGUAGES = {"de", "fr", "it"}
CAP = 100000


def body_text(xml: str) -> tuple[str, bool]:
    """Return locally parsed article text and whether XML parsing succeeded.

    The text is transient and never leaves this function's local caller.
    Includes all XML text for a conservative literal-term sanity check; this
    is not an exact reproduction of LiRI's indexed-body search.
    """
    # Parse the documented content XML, falling back to unescaped raw text if
    # a publication has malformed XML. Record the fallback in aggregate only.
    try:
        root = ET.fromstring(xml)
        return " ".join(root.itertext()), True
    except ET.ParseError:
        return html.unescape(re.sub(r"<[^>]*>", " ", xml)), False


def inspect(path: Path, start: date, end: date) -> dict:
    """Count records, uniqueness, date/language bounds and literal term hits.

    Reads only the restricted local file. Publication IDs are retained in
    memory for set comparison; the return value contains those transient sets
    plus aggregate counters. No article text is returned.
    """
    ids = set()
    counts = Counter()
    # 1. Scan each publication once using the documented metadata columns.
    for row in iter_swissdox_rows(path, FIELDS):
        counts["records"] += 1
        if not row["id"]:
            counts["missing_id"] += 1
        elif row["id"] in ids:
            counts["duplicate_id"] += 1
        else:
            ids.add(row["id"])

        # 2. Check both query filters against returned publication metadata.
        try:
            published = date.fromisoformat(row["pubtime"][:10])
        except ValueError:
            counts["invalid_date"] += 1
        else:
            if not start <= published <= end:
                counts["outside_date"] += 1
        if row["language"].lower() not in LANGUAGES:
            counts["outside_language"] += 1

        # 3. Check that the exported content contains a literal search term.
        # An absent literal is an investigation flag, not proof of an API error:
        # indexing can normalise text differently from this simple check.
        text, valid_xml = body_text(row["content"])
        if not valid_xml:
            counts["malformed_xml"] += 1
        if not any(term in text for term in TERMS):
            counts["no_literal_term"] += 1
    return {"counts": counts, "ids": ids}


def main():
    """Compare the two local extracts and save only aggregate audit findings."""
    # Parse two explicit restricted inputs; no default path can read a cloud copy.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", type=Path, required=True)
    parser.add_argument("--recent", type=Path, required=True)
    args = parser.parse_args()
    full_path = args.full.expanduser().resolve()
    recent_path = args.recent.expanduser().resolve()
    for path in (full_path, recent_path):
        if not path.is_file() or not path.name.endswith(".tsv.xz"):
            raise ValueError("Both inputs must be existing LiRI .tsv.xz files")

    # 4. Check each local extract against the query's date and language scope.
    full = inspect(full_path, date(1980, 1, 1), date(2026, 12, 14))
    recent = inspect(recent_path, date(2010, 1, 1), date(2026, 12, 14))
    full_counts, recent_counts = full["counts"], recent["counts"]
    missing_from_full = len(recent["ids"] - full["ids"])
    extra_in_full = len(full["ids"] - recent["ids"])

    # 5. Record status-count and cap checks without exposing publication IDs.
    lines = ["# Swissdox extraction quality audit", "",
             "Generated locally from restricted files. Only aggregate flags are reported. "
             "The two queries have identical terms, languages and fields; their start "
             "dates differ. The jobs ran on the same day, but not at the same instant.", "",
             "| Check | 1980–2026 | 2010–2026 |", "|---|---:|---:|",
             f"| Local publication rows | {full_counts['records']} | {recent_counts['records']} |",
             f"| Matches LiRI job result count | {full_counts['records'] == 31917} | "
             f"{recent_counts['records'] == 21426} |",
             f"| Below {CAP:,}-result cap | {full_counts['records'] < CAP} | "
             f"{recent_counts['records'] < CAP} |",
             f"| Distinct nonempty publication IDs | {len(full['ids'])} | {len(recent['ids'])} |",
             f"| Missing ID | {full_counts['missing_id']} | {recent_counts['missing_id']} |",
             f"| Duplicate ID | {full_counts['duplicate_id']} | {recent_counts['duplicate_id']} |",
             f"| Invalid publication date | {full_counts['invalid_date']} | "
             f"{recent_counts['invalid_date']} |",
             f"| Outside query date range | {full_counts['outside_date']} | "
             f"{recent_counts['outside_date']} |",
             f"| Outside de/fr/it language filter | {full_counts['outside_language']} | "
             f"{recent_counts['outside_language']} |",
             f"| Malformed exported content XML | {full_counts['malformed_xml']} | "
             f"{recent_counts['malformed_xml']} |",
             f"| No literal case-sensitive term in exported content | "
             f"{full_counts['no_literal_term']} | {recent_counts['no_literal_term']} |", "",
             "## Nested-window check", "",
             f"- IDs in 2010–2026 absent from 1980–2026: **{missing_from_full}**.",
             f"- IDs in 1980–2026 absent from 2010–2026: **{extra_in_full}**.",
             "- A nonzero absence needs investigation; daily ingestion, edits and "
             "different result ordering could affect independently run jobs. "
             "This comparison does not establish that the LiRI index contains "
             "every article published by a source.", "",
             "## What this audit cannot establish", "",
             "- Whether Swissdox@LiRI contains every relevant newspaper and every "
             "issue in 1980–2026. Compare source-year inventories with independent "
             "publisher or library records.",
             "- Whether the eight phrases retrieve all tax-haven discussion. "
             "Case, synonyms, spelling, OCR and the body-only search rule create "
             "possible omissions. Review targeted variants separately.",
             "- Whether each hit discusses Swiss haven policy or the selected ballot. "
             "That requires a separate relevance design and permitted review.", ""]
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote aggregate audit to {OUTPUT}")


if __name__ == "__main__":
    # Direct execution runs the local consistency audit.
    main()
