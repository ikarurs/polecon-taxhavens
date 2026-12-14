"""Read selected fields from a restricted Swissdox@LiRI compressed TSV.

Inputs: an existing .tsv.xz path and the requested column names.
Outputs: one dictionary per publication with only the requested fields.
Side effects: reads the input file; creates or changes no files or settings.
Used by:
- 3_newspapers/02_describe.py: rows() in the descriptive aggregation step.
- 3_newspapers/03_audit.py: inspect() in the extract-consistency audit.
"""

import csv
import itertools
import lzma
from pathlib import Path


def iter_swissdox_rows(path: Path, fields: set[str]):
    """Yield the selected column values from one compressed LiRI TSV.

    `path` is an authorised local extract; `fields` names required columns.
    Values are returned only to the local caller. The file is not modified.
    Leading LiRI comment lines are skipped only before the header.
    """
    # Allow long fields and open compressed UTF-8 data with CSV-safe newlines.
    csv.field_size_limit(2**31 - 1)
    with lzma.open(path, "rt", encoding="utf-8", newline="") as handle:
        # Skip only comments preceding the header; a later article text field
        # could itself contain a line beginning with '#'.
        for line in handle:
            if line.strip() and not line.startswith("#"):
                break
        else:
            raise ValueError("The extract has no TSV header")
        reader = csv.DictReader(itertools.chain([line], handle), delimiter="\t")
        if not fields <= set(reader.fieldnames or []):
            raise ValueError("The extract lacks required columns")
        # Return only the explicitly requested fields for each publication.
        for record in reader:
            yield {name: (record.get(name) or "").strip() for name in fields}
