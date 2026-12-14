"""Step 1: validate, submit, track and download a Swissdox@LiRI query.

Run from 4_analysis/: uv run --locked python 3_newspapers/01_acquire.py check
Inputs: one YAML under queries/; for API calls, a LiRI project key
and secret in environment variables or the unshared 4_analysis/.env.
Dependencies: httpx and PyYAML from the analysis uv environment.
Outputs: query receipts and downloaded .tsv.xz under SWISSDOX_DATA_DIR.
Creates that directory if needed. A download refuses to overwrite an existing
file. No article text enters this repository or is printed to the terminal.
Sample: exploratory German, French and Italian media publications, 2010-2026;
one row per returned publication, not necessarily one unique article text.
"""

import argparse
import hashlib
import json
import os
import re
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4

import httpx
import yaml


HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
DEFAULT_QUERY = HERE / "queries" / "haven_terms_2010_2026.yaml"
API = "https://swissdox.linguistik.uzh.ch/api"


def load_query(path: Path) -> str:
    """Return the checked YAML query from the requested specification."""
    # Read the request verbatim so the printed digest identifies the submitted bytes.
    raw = path.read_text(encoding="utf-8")
    # Parse once to reject malformed or incomplete local requests before network use.
    parsed = yaml.safe_load(raw)
    if not isinstance(parsed, dict) or not {"query", "result", "version"} <= parsed.keys():
        raise ValueError("Query needs query, result and version sections")
    return raw


def data_dir() -> Path:
    """Resolve restricted output storage; reject the project and Dropbox trees."""
    # Require an explicit location because the default working tree is Dropbox-synced.
    value = os.environ.get("SWISSDOX_DATA_DIR")
    if not value:
        raise ValueError("Set SWISSDOX_DATA_DIR outside the project and Dropbox")
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise ValueError("SWISSDOX_DATA_DIR must be absolute")
    path = path.resolve()
    dropbox = Path.home() / "Dropbox"
    # Refuse both the local project and the usual Dropbox root, including descendants.
    if path == PROJECT or PROJECT in path.parents or path == dropbox or dropbox in path.parents:
        raise ValueError("Raw Swissdox outputs cannot be saved in the project or Dropbox")
    return path


def headers() -> dict[str, str]:
    """Return project credentials for LiRI requests without logging their values."""
    # Read only the two needed names from the local unshared file, then let
    # process environment values take precedence. Never print either value.
    local = {}
    env_file = HERE.parent / ".env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            name, marker, value = line.partition("=")
            name = name.strip()
            if marker and name in {"SWISSDOX_API_KEY", "SWISSDOX_SECRET", "SWISSDOX_API_SECRET"}:
                local[name] = value.strip().strip('"').strip("'")
    key = os.environ.get("SWISSDOX_API_KEY") or local.get("SWISSDOX_API_KEY")
    secret = (os.environ.get("SWISSDOX_API_SECRET") or os.environ.get("SWISSDOX_SECRET")
              or local.get("SWISSDOX_API_SECRET") or local.get("SWISSDOX_SECRET"))
    if not key or not secret:
        raise ValueError("Set SWISSDOX_API_KEY and SWISSDOX_SECRET in 4_analysis/.env or the environment")
    return {"X-API-Key": key, "X-API-Secret": secret}


def request(method: str, endpoint: str, **kwargs):
    """Call one documented API endpoint and return its parsed JSON response."""
    # Apply a finite timeout and surface HTTP errors without printing credentials.
    with httpx.Client(timeout=60) as client:
        response = client.request(method, f"{API}/{endpoint}", headers=headers(), **kwargs)
        response.raise_for_status()
        result = response.json()
    return result


def safe_query_id(value: str) -> str:
    """Accept only an opaque ID usable in the status URL and receipt name."""
    # Prevent a supplied ID from changing the endpoint or output directory.
    if not re.fullmatch(r"[A-Za-z0-9_-]+", value):
        raise ValueError("Invalid query ID")
    return value


def status(query_id: str) -> dict:
    """Return the status response for exactly one previously submitted job."""
    # LiRI currently wraps the single requested job in a one-element list.
    safe_id = safe_query_id(query_id)
    result = request("GET", f"status/{safe_id}")
    if isinstance(result, list) and len(result) == 1:
        result = result[0]
    if not isinstance(result, dict) or result.get("id") != safe_id:
        raise ValueError("Unexpected LiRI status response for this query ID")
    return result


def download_url(record: dict) -> str:
    """Extract a LiRI download path, restricted to the documented API host."""
    # Server versions may name the link differently; inspect only known fields.
    candidate = record.get("download_url") or record.get("downloadUrl") or record.get("url")
    if not isinstance(candidate, str):
        raise ValueError("Completed status has no recognised download URL; inspect status metadata")
    parsed = urlparse(candidate)
    if parsed.scheme != "https" or parsed.netloc != "swissdox.linguistik.uzh.ch":
        raise ValueError("Download URL is not on the LiRI host")
    if not parsed.path.startswith("/api/download/") or not parsed.path.endswith(".tsv.xz"):
        raise ValueError("Download URL is not a LiRI TSV.XZ result")
    return candidate


def save_download(query_id: str, record: dict) -> Path:
    """Stream a completed dataset to restricted storage without replacing a file."""
    # Derive a local basename from the validated service URL, not from user input.
    url = download_url(record)
    target_dir = data_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{query_id}__{Path(urlparse(url).path).name}"
    # Open exclusively and remove a partial file if transfer fails.
    created = False
    try:
        with httpx.Client(timeout=120) as client, client.stream("GET", url, headers=headers()) as response:
            response.raise_for_status()
            with target.open("xb") as handle:
                created = True
                for chunk in response.iter_bytes():
                    handle.write(chunk)
    except Exception:
        if created:
            target.unlink()
        raise
    return target


def main() -> None:
    """Dispatch offline inspection, validation, live submission and retrieval."""
    # 1. Parse one action so network work is explicit at the command line.
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    check = sub.add_parser("check", help="Inspect the YAML offline")
    check.add_argument("--query", type=Path, default=DEFAULT_QUERY)
    submit = sub.add_parser("submit", help="Validate or submit the query")
    submit.add_argument("--query", type=Path, default=DEFAULT_QUERY)
    mode = submit.add_mutually_exclusive_group(required=True)
    mode.add_argument("--test", action="store_true", help="Ask LiRI to validate only")
    mode.add_argument("--live", action="store_true", help="Run the query")
    for action in ("status", "download"):
        sub.add_parser(action).add_argument("query_id")
    args = parser.parse_args()

    # 2. Check local query bytes before any API submission.
    if args.action in {"check", "submit"}:
        query_path = args.query.expanduser().resolve()
        # Restrict submitted specifications to the documented module folder.
        if query_path.parent != HERE / "queries" or query_path.suffix != ".yaml":
            raise ValueError("--query must be a YAML file in 3_newspapers/queries")
        raw = load_query(query_path)
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        if args.action == "check":
            print(f"Query: {query_path}\nSHA-256: {digest}\n{raw}")
            return

        # 3. Send a project-linked query. The test flag avoids retrieval.
        # Check storage before submission so a live query cannot be orphaned locally.
        if args.live:
            data_dir()
        payload = {"name": f"{query_path.stem}_{digest[:12]}", "query": raw}
        # LiRI documents validation by adding `test`; omit it entirely for a live run.
        if args.test:
            payload["test"] = "1"
        result = request("POST", "query", data=payload)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        if args.live:
            # Keep the query fingerprint in restricted storage for later audit.
            folder = data_dir()
            folder.mkdir(parents=True, exist_ok=True)
            receipt = folder / f"submission_{digest[:12]}_{uuid4().hex[:8]}.json"
            with receipt.open("x", encoding="utf-8") as handle:
                json.dump({"query_sha256": digest, "response": result}, handle, indent=2)
        return

    # 4. Check a previously submitted job without revealing article content.
    record = status(args.query_id)
    if args.action == "status":
        print(json.dumps({key: value for key, value in record.items() if key != "yaml"}, indent=2, ensure_ascii=False))
        return

    # 5. Download only when the status provides a recognised result URL.
    target = save_download(safe_query_id(args.query_id), record)
    print(f"Saved restricted dataset: {target} ({target.stat().st_size} bytes)")


if __name__ == "__main__":
    # Direct execution begins the numbered acquisition protocol.
    main()
