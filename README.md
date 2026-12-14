# The political economy of tax havens

This repository contains the analysis code for a study of domestic support for Switzerland's role as a tax haven. Its root corresponds to `4_analysis/` in the research project.

Start with the [vote identification protocol](1_vote_identification/README.md). The six numbered scripts prepare federal ballots, screen for plausible relevance, propose and judge classifications, compare them with historical decisions, and publish a versioned vote register.

For newspaper discussion, use the
[Swissdox acquisition protocol](3_newspapers/README.md). Restricted article
texts are downloaded outside this project and Dropbox.

## Running locally

From the repository root, install the shared Python environment and run the offline pipeline tests with synthetic ballots.

```sh
uv sync --locked --python 3.12
uv run --locked python -m unittest discover -s 1_vote_identification
```

For a full research run, place this checkout at `4_analysis/` within the project. Preparation reads local processed data, historical reference files in `_archive/`, and source material at the path supplied to the script. These inputs and generated run outputs are held separately from Git.
