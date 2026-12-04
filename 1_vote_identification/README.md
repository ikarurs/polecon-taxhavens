# Vote identification
       
This module starts with decided Swiss federal ballots from 1981. A cheap screen advances plausible or uncertain cases. A proposer reviews each candidate, a judge assesses every proposal, and an offline comparison with the archived classification precedes publication.

| Script | Main output under the run directory |
|---|---|
| `00_prepare.py` | `inventory.json`, `coverage.json`, and content-addressed ballot packets |
| `01_screen.py` | `pilot/screen.json` or `full/screen.json` |
| `02_propose.py` | Structured proposals, evidence quotations, policy types and directions |
| `03_judge.py` | Independent judgments and explanations of agreement or revision |
| `04_assess_agreement.py` | `agreement/model/` and optionally `agreement/reviewed/`, each with a Markdown report, vote-level CSV, input fingerprint and costs |
| `05_publish.py` | Versioned vote register in local processed data and shortlist in the run folder |

## Environment and inventory

All analysis stages share the project, lockfile and virtual environment in `4_analysis/`. Run the examples below from `1_vote_identification/`; uv discovers its parent project automatically. From `4_analysis/`, prefix script and relative config paths with `1_vote_identification/`. On Urs's Windows machine uv is also available at `$env:USERPROFILE/.local/bin/uv.exe`.

Read the numbered scripts in order for the research protocol. Shared ballot, file, comparison and model-call operations live in `../utilities/`.

```sh
uv sync --locked --python 3.12
uv run --locked python 00_prepare.py --latest --fetch-missing --cutoff 2026-12-03 --source-root "/path/to/Dropbox/PolEcon_taxhaven"
```

The prepared December snapshot is under `output/current/`. The four public booklet downloads are saved as extracted text. The source workbook comes from [Swissvotes](https://swissvotes.ch/page/dataset), distributed by Année Politique Suisse, University of Bern, under CC BY 4.0. To use a specific workbook, replace `--latest` with `--workbook PATH`. Use a new `--run-dir` for a revised inventory. Keep run directories local. The shared project is read as a source.

Preparation reuses the archived vote identifier conventions, booklet index, legal texts, cached Swissvotes descriptions and historical exports. Source packets retain document identifiers, provenance, and the complete source text. Ballot-day booklets shared between questions are labelled explicitly. The screen uses the ballot-specific legal text and an available isolated summary or description. The detailed stages receive all indexed text, including shared sections with attribution instructions. For oversized texts the stage extracts passages from overlapping source segments first. Missing essential sources and oversized extracted packets are recorded as pending. Reviewed supplementary texts can be supplied in `--supplements DIRECTORY` under subfolders named by two-decimal vote ID. A ballot-specific `booklet.txt` supplies the isolated booklet.

## Estimate, pilot, then classify

```sh
uv run --locked python 01_screen.py --config routes.groq-batch.json --pilot --dry-run
uv run --locked python 02_propose.py --config routes.groq-batch.json --pilot --dry-run
uv run --locked python 03_judge.py --config routes.groq-batch.json --pilot --dry-run
```

Dry runs are free. Before upstream results exist, the detailed estimates use historical detailed cases plus all new ballots. Token estimates use characters divided by four and the configured output cap. Actual spend depends on the flagged sample, tokenization, reasoning, repairs and any extraction calls. For the pilot, inspect the 24 archived reference cases, the 38 historical screener disagreements and 30 reproducibly sampled double negatives. Compare relevance, evidence attribution, vote direction and cost across candidate configurations before choosing the production routes. Use separate run directories for pilot comparisons to preserve the reports.

The included Groq configuration is a pilot candidate. The rate card uses USD per million input and output tokens, with the 50% batch discount applied once. Provider model and mode are configured independently for each stage. OpenAI supports batch, flex and synchronous transport here, Groq supports batch and synchronous transport, and OpenRouter supports synchronous transport. Verify pricing, structured-output support and account availability for the chosen model before a paid pilot. Supply the corresponding environment variable: `GROQ_API_KEY`, `OPENAI_API_KEY`, or `OPENROUTER_API_KEY`. Instructor prepares the strict JSON-schema request, the provider handles transport, and Pydantic validates the collected result. [Groq batch](https://console.groq.com/docs/batch) · [20B rates](https://console.groq.com/docs/model/openai/gpt-oss-20b) · [120B rates](https://console.groq.com/docs/model/openai/gpt-oss-120b)

To submit a pilot, replace `--dry-run` with `--resume` on the screen command. Repeat it to collect the batch. Once the stage is complete, do the same for the proposer and judge in order. Preparation and pilot artifacts stay local. Remove `--pilot` to run the full inventory. The sibling `call_cache/` stores exact rendered requests, raw responses, usage and provider job IDs. Validated requests can be reused between pilot and full runs. Invalid outputs, including unmatched evidence quotations, get one repair request. Expired or missing batch rows receive the same individual retry. Pending records are visible in stage outputs and the comparison.

## Compare and publish

```sh
uv run --locked python 04_assess_agreement.py --pilot
uv run --locked python 04_assess_agreement.py
uv run --locked python 04_assess_agreement.py --reviews reviews.csv
uv run --locked python 05_publish.py --version 2026_12_v1 --reviews reviews.csv
```

Use the pilot assessment after the pilot, and the full assessment after the full run. Human decisions are optional. A review CSV has columns `anr,decision,side,baseline,reviewer,date,reason`. Each row requires a decision, reviewer, ISO date and reason. Set side and baseline together for a direction change. Compare the model-only decisions first, then supply the same review file to assessment and publication. Publication verifies the assessment fingerprint and complete stage coverage, and refuses to replace a different release with the same version.

The headline comparison uses the ten-vote November shortlist. Separate sections cover actual screening flags, detailed review under the broader historical definition, the historical 20, policy type, directions under both baselines and final coding. New ballots and unresolved decisions appear separately. The historical reference decisions are used for evaluation only. The new classifier templates and shared codebook are in `prompts/`.

Run the offline integration and regression tests with `uv run --locked python -m unittest -v`.
