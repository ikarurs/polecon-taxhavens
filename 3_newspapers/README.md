# Newspaper coverage and discussion

This module begins with acquisition of Swiss media articles for the study of
public discussion of haven-related federal ballots. The first collections are
broad, multilingual term searches from 2010-01-01 and 1980-01-01, respectively,
through 2026-12-14. They are exploratory corpora, not yet ballot-specific
samples or a complete universe of
Swiss newspaper articles.

| Step | File | Result |
|---|---|---|
| 1. Acquisition | `01_acquire.py`, `queries/haven_terms_*_2026.yaml` | Project-linked Swissdox@LiRI queries and restricted `.tsv.xz` downloads |
| 2. Descriptives | `02_describe.py` | Aggregate report and CSV tables under `output/` |
| 3. Quality audit | `03_audit.py` | Aggregate checks under `output/quality_audit.md` |

## Before running

Register the research project at [Swissdox@LiRI](https://swissdox.linguistik.uzh.ch/)
and generate its API key and secret under Projects. This is separate from
Swissdox Essentials. Read the [current terms](https://www.liri.uzh.ch/en/services/swissdox.html)
before submitting a query. In particular, raw text must stay on an authorised
researcher's local device or institutional infrastructure. It must not be put
in this Dropbox-synced project, Git, third-party cloud storage, or an AI system.
The July 2026 terms prohibit submitting even excerpts, metadata, annotations,
or derivatives to generative AI systems without prior written permission from
Swissdox and UZH. Do not copy downloaded rows into this chat.

Set `SWISSDOX_DATA_DIR` to an **absolute path outside the project and Dropbox**.
The unshared `4_analysis/.env` supplies `SWISSDOX_API_KEY` and
`SWISSDOX_SECRET`. The script reads them without printing them; environment
variables of the same names take precedence. From `4_analysis/`:

```powershell
uv run --locked python 3_newspapers/01_acquire.py check
uv run --locked python 3_newspapers/01_acquire.py submit --test
uv run --locked python 3_newspapers/01_acquire.py submit --live
uv run --locked python 3_newspapers/01_acquire.py status QUERY_ID
uv run --locked python 3_newspapers/01_acquire.py download QUERY_ID

# For the expanded historical query, add this option to check or submit:
# --query 3_newspapers/queries/haven_terms_1980_2026.yaml
```

`check` is offline and prints the query and its SHA-256 digest. `submit --test`
asks LiRI to validate the YAML without running a retrieval. Inspect the returned
validation message before `--live`. The live submission records the query ID
in the restricted data directory. `status` retrieves the current job status;
`download` retrieves only a completed job and saves its compressed TSV in that
same directory. The script never prints article content. The query has a
100,000-result cap, which must be compared with the completed job's result
count before analysis.

## First acquisition: 2026-12-14

LiRI accepted the API validation and live query. Job
`82988293-415e-4c64-9c68-bb500b9169da` completed with 21,426 records,
below the cap. The compressed result (36,161,000 bytes) is in
`C:/Users/umaier/swissdox_restricted/`; its XZ stream passed an integrity read.
This folder is outside the project and Dropbox. No article text was inspected
or sent to an AI service. The query's exact terms and date range are frozen in
`queries/haven_terms_2010_2026.yaml`.

## Descriptive report

Run `02_describe.py --input PATH_TO_DOWNLOADED_TSV_XZ` from `4_analysis/`.
It reads the restricted file locally and writes aggregate counts to
`3_newspapers/output/summary.md` and six CSV tables. It never writes article
text, headlines, document IDs or row-level metadata to the project. Its
newspaper-type proxy uses PDLN codes for daily and weekly newspapers; online
feeds classified WWE remain in the all-media counts. The output folder is
ignored by Git. Under LiRI's July 2026 terms, do not paste even the derived
statistics into an AI chat without Swissdox and UZH's written permission.

For the expanded extract, run from `4_analysis/`:

```powershell
uv run --locked python 3_newspapers/02_describe.py --input PATH_TO_1980_TSV_XZ --output 3_newspapers/output/1980_2026 --start-date 1980-01-01 --end-date 2026-12-14
```

The separate output path preserves the earlier report and labels the new
report with the right period.

## Quality audit

`03_audit.py` compares the two restricted extracts locally. It checks row
counts against LiRI's job totals, the 100,000-result cap, missing and repeated
publication IDs, date and language bounds, literal keyword presence in
exported content, and whether the 2010-window IDs are contained in the
1980-window extract. Its [aggregate report](output/quality_audit.md) contains
no article text or publication IDs. The audit cannot prove that LiRI indexes
every relevant newspaper issue or that these eight phrases capture every
discussion of tax havens. Those require a title-year inventory and an
independent publisher or library coverage comparison.

## Expanded acquisition: 2026-12-14

LiRI validated and completed `queries/haven_terms_1980_2026.yaml`. Job
`5b1d5fdc-78b1-4029-b43c-29837e585560` returned 31,917 records, below the
100,000 cap. Its compressed result (54,155,740 bytes) is in
`C:/Users/umaier/swissdox_restricted/`; the aggregate report and CSVs are in
`output/1980_2026/`. The original 2010-2026 extract and report were preserved.

The query deliberately leaves sources and document types unrestricted to gauge
volume. It therefore includes online and other media, not just newspapers.
Terms are OR-ed and the search is case-sensitive; the first results should be
checked for spelling variants, false positives and coverage before defining a
newspaper sample. Query matching is against article body text, excluding
headlines, captions, author names and tables. Preserve `id` and `content_id`
because publications and repeated article content are distinct units.

References: [query syntax](https://swissdox.linguistik.uzh.ch/manual/query.html),
[API endpoints](https://swissdox.linguistik.uzh.ch/manual/api.html), and
[metadata definitions](https://swissdox.linguistik.uzh.ch/manual/core/start.html).
