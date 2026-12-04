"""Shared vote identifiers, ballot sample and atomic local file operations.
Imported by the numbered scripts in the analysis uv project. Explicit calls below
read or replace the specified JSON, CSV or text files."""

import argparse
import csv
import hashlib
import io
import json
import os
import tempfile
from decimal import Decimal
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / "1_vote_identification"
ROOT = MODULE.parents[1]
ARCHIVE = ROOT / "4_analysis/_archive/2_vote_classification"
OUTPUT = MODULE / "output"


def key(value):
    """Return a two-decimal Swissvotes ID from value; reject non-finite or over-precise identifiers.
    Used by:
      4_analysis/1_vote_identification/00_prepare.py: ids, inventory
      4_analysis/utilities/vote_files.py: indexed"""
    # Parse decimal identifiers exactly and reject unsupported precision.
    number = Decimal(str(value))
    if not number.is_finite() or number != number.quantize(Decimal(".01")):
        raise ValueError(f"Invalid Swissvotes identifier {value}")
    return f"{number:.2f}"


def digest(value):
    """Return the SHA-256 of a JSON-serializable value using sorted keys and UTF-8.
    Used by:
      4_analysis/1_vote_identification/00_prepare.py: prepare
      4_analysis/1_vote_identification/02_propose.py: propose
      4_analysis/1_vote_identification/03_judge.py: judge
      4_analysis/1_vote_identification/04_assess_agreement.py: assess
      4_analysis/1_vote_identification/05_publish.py: publish
      4_analysis/1_vote_identification/test_pipeline.py: test_classify_assess_review_publish, test_validation_failure_and_partial_batch
      4_analysis/utilities/vote_comparison.py: comparison_inputs
      4_analysis/utilities/vote_requests.py: load_packet, resolve, save_stage
      4_analysis/utilities/vote_transport.py: batch"""
    # Serialize with stable key order before hashing the bytes.
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def write(path, content):
    """Atomically replace path with UTF-8 content, creating its parent directories as needed.
    Used by:
      4_analysis/1_vote_identification/00_prepare.py: prepare
      4_analysis/1_vote_identification/04_assess_agreement.py: assess
      4_analysis/1_vote_identification/05_publish.py: publish
      4_analysis/utilities/vote_files.py: save, table
      4_analysis/utilities/vote_transport.py: batch"""
    # Create the parent, write a sibling temporary file, then replace the target atomically.
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=path.parent, delete=False, mode="w", encoding="utf-8", newline=""
    ) as f:
        f.write(content)
    os.replace(f.name, path)


def save(path, obj):
    """Serialize obj as indented JSON and atomically replace path.
    Used by:
      4_analysis/1_vote_identification/00_prepare.py: prepare
      4_analysis/1_vote_identification/04_assess_agreement.py: assess
      4_analysis/1_vote_identification/05_publish.py: publish
      4_analysis/1_vote_identification/test_pipeline.py: test_classify_assess_review_publish, test_validation_failure_and_partial_batch
      4_analysis/utilities/vote_requests.py: resolve, save_stage
      4_analysis/utilities/vote_transport.py: batch, dispatch"""
    # Render readable JSON before the atomic write.
    write(path, json.dumps(obj, ensure_ascii=False, indent=2))


def read(path):
    """Read UTF-8 JSON at path into memory.
    Used by:
      4_analysis/1_vote_identification/00_prepare.py: prepare
      4_analysis/1_vote_identification/01_screen.py: CLI
      4_analysis/1_vote_identification/02_propose.py: CLI, propose
      4_analysis/1_vote_identification/03_judge.py: CLI, judge
      4_analysis/1_vote_identification/04_assess_agreement.py: assess
      4_analysis/1_vote_identification/05_publish.py: publish
      4_analysis/1_vote_identification/test_pipeline.py: test_bad_quote_gets_one_repair, test_classify_assess_review_publish, test_validation_failure_and_partial_batch
      4_analysis/utilities/vote_comparison.py: comparison_inputs, usage_summary
      4_analysis/utilities/vote_requests.py: load_packet, settings
      4_analysis/utilities/vote_transport.py: batch, dispatch"""
    # Decode UTF-8 before parsing the stored JSON value.
    return json.loads(path.read_text(encoding="utf-8"))


def rows(path):
    """Read the UTF-8 CSV at path as a list of string-valued dictionaries.
    Used by:
      4_analysis/1_vote_identification/00_prepare.py: prepare
      4_analysis/1_vote_identification/05_publish.py: publish
      4_analysis/1_vote_identification/test_pipeline.py: test_classify_assess_review_publish
      4_analysis/utilities/vote_comparison.py: comparison_inputs"""
    # Accept CSV with or without a byte-order mark and retain string columns.
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def indexed(records):
    """Return records keyed by canonical anr; reject duplicates before a vote-level join.
    Used by:
      4_analysis/1_vote_identification/00_prepare.py: inventory, prepare
      4_analysis/1_vote_identification/test_pipeline.py: test_vote_keys_and_shared_booklet_screen
      4_analysis/utilities/vote_comparison.py: comparison_inputs"""
    result = {}
    for row in records:
        # Normalize each identifier before checking uniqueness.
        vote = key(row["anr"])
        if vote in result:
            raise ValueError(f"Duplicate vote {vote}")
        result[vote] = row
    return result


def table(path, records):
    """Atomically replace path with CSV records using the first row for column order.
    Used by:
      4_analysis/1_vote_identification/04_assess_agreement.py: assess
      4_analysis/1_vote_identification/05_publish.py: publish"""
    # Write the header and records in memory, then replace the destination.
    f = io.StringIO(newline="")
    writer = csv.DictWriter(f, fieldnames=list(records[0]))
    writer.writeheader()
    writer.writerows(records)
    write(path, f.getvalue())


def parser(description):
    """Return a CLI parser with description and the shared local run-directory default.
    Used by:
      4_analysis/1_vote_identification/00_prepare.py: CLI
      4_analysis/1_vote_identification/04_assess_agreement.py: CLI
      4_analysis/1_vote_identification/05_publish.py: CLI
      4_analysis/utilities/vote_requests.py: settings"""
    # Register the description and default run directory.
    p = argparse.ArgumentParser(description=description)
    p.add_argument("--run-dir", type=Path, default=OUTPUT / "current")
    return p


def ballot_sample(inv, pilot):
    """Return the frozen pilot IDs when pilot is true, otherwise every sorted inventory ID.
    Used by:
      4_analysis/1_vote_identification/01_screen.py: screen
      4_analysis/1_vote_identification/02_propose.py: propose
      4_analysis/1_vote_identification/03_judge.py: judge
      4_analysis/utilities/vote_comparison.py: comparison_inputs"""
    # Use stored pilot membership or the complete inventory in canonical order.
    return inv["pilot"] if pilot else sorted(inv["ballots"])
