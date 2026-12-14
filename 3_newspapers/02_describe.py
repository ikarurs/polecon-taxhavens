"""Step 2: aggregate a restricted Swissdox extract without exporting records.

Run from 4_analysis/: uv run --locked python 3_newspapers/02_describe.py --input PATH.tsv.xz
Input: one completed Swissdox@LiRI TSV.XZ download with publication metadata.
Dependencies: Python standard library only.
Outputs: summary.md and aggregate CSV tables in 3_newspapers/output/;
overwrites only those generated files. No raw text, IDs, headlines or row-level
metadata are written there or printed. Unit: one returned publication record.
Sample: the broad dated query selected by the caller; newspaper-type items
are defined below.
"""

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

# Direct execution needs the analysis root on the import path for shared readers.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from utilities.swissdox_tsv import iter_swissdox_rows


HERE = Path(__file__).resolve().parent
OUTPUT = HERE / "output"
# PDLN types for daily/weekly newspapers; WWE online editions are excluded.
NEWSPAPER_TYPES = {"PND", "PRD", "PLD", "PJO", "PLW", "PID"}
TYPE_NAMES = {"NNE": "News agency", "PID": "International daily newspaper",
              "PJO": "Regional weekly press", "PLD": "Local daily newspaper",
              "PLW": "Local weekly newspaper", "PMA": "Magazine",
              "PND": "National daily newspaper", "PRD": "Regional daily newspaper",
              "TNT": "National TV", "WWE": "Online medium"}
LANGUAGE_NAMES = {"de": "German", "fr": "French", "it": "Italian",
                  "rm": "Romansh", "en": "English"}
FIELDS = {"id", "content_id", "pubtime", "medium_code", "medium_name",
          "language", "doctype"}


def rows(path: Path):
    """Yield only needed metadata from the restricted compressed TSV.

    The article content stays inside the CSV reader and is never accessed by
    this function. Leading LiRI comment lines are skipped before the header.
    """
    # The shared reader validates the header and yields only needed metadata.
    yield from iter_swissdox_rows(path, FIELDS)


def pct(part: int, whole: int) -> str:
    """Format a one-decimal share, including an empty-denominator case."""
    return f"{100 * part / whole:.1f}" if whole else "0.0"


def csv_table(path: Path, header: list, body: list):
    """Replace one CSV with grouped counts and no publication-level rows."""
    # Use newline='' for identical rows on Windows and macOS.
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(body)


def md_table(header: list, body: list) -> str:
    """Render aggregate rows as a Markdown table."""
    # Escape pipe symbols in source names before joining columns.
    def line(values):
        """Format one aggregate table row without changing its values."""
        return "| " + " | ".join(str(v).replace("|", "\\|") for v in values) + " |"
    return "\n".join([line(header), line(["---"] * len(header)),
                      *(line(values) for values in body)])


def summarize(path: Path) -> dict:
    """Return counters for type, language, source, year and repeated content.

    Publication IDs and content IDs are held transiently for distinct counts;
    only their counts, never the ID values, leave this function.
    """
    counts = {name: Counter() for name in ("type", "lang", "news_lang", "source",
                                          "news_source", "year", "news_year", "year_lang")}
    seen_publications = set()
    seen_content = set()
    total = news = repeated = missing_content = missing_year = 0
    # 1. Count each returned publication and its documented PDLN source type.
    for row in rows(path):
        total += 1
        kind = row["doctype"] or "(missing)"
        language = row["language"].lower() or "(missing)"
        source = row["medium_name"] or row["medium_code"] or "(missing)"
        year = row["pubtime"][:4]
        is_news = kind in NEWSPAPER_TYPES
        counts["type"][kind] += 1
        counts["lang"][language] += 1
        counts["source"][source] += 1
        # 2. Keep publication identity separate from syndicated/shared content.
        if row["id"]:
            seen_publications.add(row["id"])
        if row["content_id"]:
            repeated += row["content_id"] in seen_content
            seen_content.add(row["content_id"])
        else:
            missing_content += 1
        # 3. Count year and language coverage, flagging absent publication dates.
        if len(year) == 4 and year.isdigit():
            counts["year"][year] += 1
            counts["year_lang"][(year, language)] += 1
            if is_news:
                counts["news_year"][year] += 1
        else:
            missing_year += 1
        # 4. Count newspaper-type records separately from all media records.
        if is_news:
            news += 1
            counts["news_lang"][language] += 1
            counts["news_source"][source] += 1
    if not total:
        raise ValueError("The extract has no publication records")
    return {"counts": counts, "total": total, "news": news, "repeated": repeated,
            "missing_content": missing_content, "missing_year": missing_year,
            "unique_publications": len(seen_publications), "unique_content": len(seen_content)}


def produce(stats: dict, output: Path, start_date: str, end_date: str):
    """Write grouped CSVs and a report labelled with the query's date bounds."""
    counts, total, news = stats["counts"], stats["total"], stats["news"]
    types = counts["type"]
    languages, news_languages = counts["lang"], counts["news_lang"]
    sources, news_sources = counts["source"], counts["news_source"]
    years, news_years = counts["year"], counts["news_year"]
    # 5. Sort group counts reproducibly and compute explicit denominators.
    type_rows = [[code, TYPE_NAMES.get(code, "Other / unclassified"), n,
                  pct(n, total), "yes" if code in NEWSPAPER_TYPES else "no"]
                 for code, n in types.most_common()]
    language_rows = [[code, LANGUAGE_NAMES.get(code, "Other / unknown"), languages[code],
                      pct(languages[code], total), news_languages[code],
                      pct(news_languages[code], news)]
                     for code in sorted(set(languages) | set(news_languages))]
    source_rows = [[i, name, n, pct(n, total)]
                   for i, (name, n) in enumerate(sources.most_common(), 1)]
    news_source_rows = [[i, name, n, pct(n, news)]
                        for i, (name, n) in enumerate(news_sources.most_common(), 1)]
    year_rows = [[year, years[year], news_years[year], pct(news_years[year], years[year])]
                 for year in sorted(years)]
    year_language_rows = [[year, language, n]
                          for (year, language), n in sorted(counts["year_lang"].items())]
    top5_all = sum(n for _, n in sources.most_common(5))
    top5_news = sum(n for _, n in news_sources.most_common(5))
    hhi_all = sum((n / total) ** 2 for n in sources.values())
    hhi_news = sum((n / news) ** 2 for n in news_sources.values()) if news else 0
    # 6. Write only aggregate tables; source text and IDs never enter output.
    output.mkdir(parents=True, exist_ok=True)
    csv_table(output / "document_types.csv",
              ["doctype", "description", "records", "share_percent", "newspaper_type"], type_rows)
    csv_table(output / "languages.csv",
              ["language", "description", "all_records", "all_share_percent",
               "newspaper_records", "newspaper_share_percent"], language_rows)
    csv_table(output / "sources_all.csv",
              ["rank", "source", "records", "share_percent"], source_rows)
    csv_table(output / "sources_newspapers.csv",
              ["rank", "source", "records", "share_percent"], news_source_rows)
    csv_table(output / "years.csv",
              ["year", "all_records", "newspaper_records", "newspaper_share_percent"], year_rows)
    csv_table(output / "year_language.csv",
              ["year", "language", "records"], year_language_rows)
    # 7. Explain scope and limitations before the requested figures.
    report = ["# Swissdox haven-term extract: descriptive overview", "",
              "Generated locally from the restricted extract. These are aggregate counts only. "
              f"The query searches body text for tax-haven terms from {start_date} to "
              f"{end_date} without a source filter. Counts are retrieved matches, not "
              "the universe of published Swiss newspaper articles or a ballot sample.", "",
              "## Records and newspaper-type items", "",
              f"- Returned publication records: **{total:,}**.",
              f"- Distinct nonempty publication IDs: **{stats['unique_publications']:,}**.",
              f"- Newspaper-type records: **{news:,}** ({pct(news, total)}% of all).",
              f"- Other or unclassified records: **{total - news:,}**.",
              "- Newspaper-type means PND, PRD, PLD, PJO, PLW or PID. Online editions "
              "classified WWE are outside this proxy even when a newspaper publishes them. "
              "The extract has no simple article-versus-nonarticle flag; the document-type "
              "table gives the precise operational classification.", "",
              "## Languages", "",
              md_table(["Code", "Language", "All", "All %", "Newspaper", "Newspaper %"],
                       language_rows), "", "## Document types", "",
              md_table(["Code", "Type", "Records", "All %", "Newspaper proxy"], type_rows), "",
              "## Source concentration", "",
              f"- All results: **{len(sources):,}** sources; top five contribute "
              f"**{top5_all:,}** records (**{pct(top5_all, total)}%**); "
              f"Herfindahl index **{hhi_all:.4f}**.",
              f"- Newspaper-type results: **{len(news_sources):,}** sources; top five "
              f"contribute **{top5_news:,}** records (**{pct(top5_news, news)}%**); "
              f"Herfindahl index **{hhi_news:.4f}**.",
              "- Sources are Swissdox medium names. A publisher's print and online feeds or "
              "regional editions may appear separately.", "",
              "### Top ten sources, all records", "",
              md_table(["Rank", "Source", "Records", "All %"], source_rows[:10]), "",
              "### Top ten newspaper-type sources", "",
              md_table(["Rank", "Source", "Records", "Newspaper %"],
                       news_source_rows[:10]), "", "## Time coverage", "",
              md_table(["Year", "All", "Newspaper", "Newspaper %"], year_rows), "",
              "2026 ends on 14 December. Yearly counts also reflect source coverage and "
              "the frequency of these search terms.", "", "## Repeated content and missing fields", "",
              f"- Records whose content ID was seen earlier: **{stats['repeated']:,}** "
              f"({pct(stats['repeated'], total)}%); this flags shared content, not an "
              "editorial duplication judgment.",
              f"- Distinct nonempty content IDs: **{stats['unique_content']:,}**.",
              f"- Missing content ID: **{stats['missing_content']:,}**; missing or "
              f"unparseable publication year: **{stats['missing_year']:,}**.", "",
              "The adjacent CSVs contain the full aggregate tables. No publication-level "
              "records or source text are exported.", ""]
    (output / "summary.md").write_text("\n".join(report), encoding="utf-8")


def main():
    """Parse the restricted input and run the local descriptive stage."""
    # Require an explicit existing compressed download, never a repo raw path.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--start-date", default="2010-01-01")
    parser.add_argument("--end-date", default="2026-12-14")
    args = parser.parse_args()
    path = args.input.expanduser().resolve()
    output = args.output.expanduser().resolve()
    if not path.is_file() or not path.name.endswith(".tsv.xz"):
        raise ValueError("--input must be an existing Swissdox .tsv.xz file")
    # Process locally and print only the destination, never article data.
    if output != OUTPUT and OUTPUT not in output.parents:
        raise ValueError("--output must be within 3_newspapers/output")
    produce(summarize(path), output, args.start_date, args.end_date)
    print(f"Wrote aggregate report and tables to {output}")


if __name__ == "__main__":
    # Direct execution begins step 2 after acquisition.
    main()
