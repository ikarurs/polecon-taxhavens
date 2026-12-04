"""Build and validate model requests for one ballot or source segment at a time.
Imported by steps 01-03 using Instructor and Pydantic in the shared uv environment.
Dry runs estimate tokens. Execution caches requests and responses and updates stage JSON."""

import json
import math
from pathlib import Path

from pydantic import ValidationError

from .vote_files import MODULE, digest, parser, read, save
from .vote_schemas import Extract
from .vote_transport import PROVIDERS, dispatch, request_body

PROMPTS = MODULE / "prompts"


def text(name):
    """Read the named UTF-8 template from the identification module's prompts folder.
    Used by:
      4_analysis/utilities/vote_requests.py: messages, save_stage"""
    return (PROMPTS / f"{name}.md").read_text(encoding="utf-8")


def normalize(value):
    """Collapse whitespace in a source or quote for exact evidence matching.
    Used by:
      4_analysis/utilities/vote_requests.py: validate"""
    return " ".join(value.split())


def validate(schema, raw, docs):
    """Parse one provider response using schema and verify all quotations against docs; return a dictionary.
    Used by:
      4_analysis/1_vote_identification/test_pipeline.py: test_validation_failure_and_partial_batch
      4_analysis/utilities/vote_requests.py: resolve"""
    # Reject provider errors and unfinished completions before parsing the requested schema.
    if "error" in raw:
        raise ValueError(str(raw["error"]))
    choice = raw["choices"][0]
    if choice.get("finish_reason") != "stop":
        raise ValueError(f"Incomplete completion: {choice.get('finish_reason')}")
    result = schema.model_validate_json(choice["message"]["content"])
    # Check source IDs and whitespace-normalized quotations, then return the validated fields.
    for name in ("evidence", "contrary_evidence", "passages"):
        for e in getattr(result, name, []):
            if (
                not e.quote.strip()
                or e.source not in docs
                or normalize(e.quote) not in normalize(docs[e.source])
            ):
                raise ValueError(f"Unverified quotation in {e.source}")
    return result.model_dump()


def resolve(tasks, schema, route, root, execute, accounting=None):
    """Estimate the routed tasks; on execute cache responses under root, update accounting and return validated decisions by ID.
    Used by:
      4_analysis/1_vote_identification/01_screen.py: screen
      4_analysis/1_vote_identification/02_propose.py: propose
      4_analysis/1_vote_identification/03_judge.py: judge
      4_analysis/1_vote_identification/test_pipeline.py: test_bad_quote_gets_one_repair
      4_analysis/utilities/vote_requests.py: evidence_tasks"""
    # 1. Render the schema and fingerprint each routed request for caching.
    bodies, lookup = {}, {}
    for vote, (messages, docs) in tasks.items():
        body = request_body(schema, messages, route)
        k = digest([vote, body, route["provider"], route["mode"]])
        bodies[k] = body
        lookup[k] = vote
    # Approximate input tokens, price the output cap and print the dry-run estimate.
    estimated = sum(
        math.ceil(len(json.dumps(b, ensure_ascii=False)) / 4) for b in bodies.values()
    )
    ceiling = (
        estimated * route["input_rate"]
        + len(bodies) * route["output_limit"] * route["output_rate"]
    ) / 1e6
    print(
        f"{schema.__name__}: {len(bodies)} requests, approx {estimated:,} input tokens, "
        f"estimate at output cap USD {ceiling:.4f} (before repairs)"
    )
    if not execute:
        return {}
    results = {}
    # 2. Save request bodies, collect cached or live responses, and allow one repair.
    for attempt in range(2):
        if not bodies:
            break
        for k, b in bodies.items():
            save(root / "requests" / f"{k}.json", b)
        raw = dispatch(root, bodies, route)
        repairs, repaired_lookup = {}, {}
        for k, r in raw.items():
            if accounting is not None:
                # Record provider cost if available; otherwise price the reported usage at the configured rates.
                usage = r.get("usage") or {}
                input_tokens = usage.get("prompt_tokens", 0)
                output_tokens = usage.get("completion_tokens", 0)
                cost = usage.get("estimated_cost")
                accounting[k] = {
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "cost_usd": (
                        cost
                        if cost is not None
                        else (
                            input_tokens * route["input_rate"]
                            + output_tokens * route["output_rate"]
                        )
                        / 1e6
                    )
                    if usage
                    else None,
                }
            vote = lookup[k]
            try:
                # Attach the verified decision or retain the validation failure on this ballot.
                obj = validate(schema, r, tasks[vote][1])
                results[vote] = {"status": "done", "value": obj, "request": k}
            except (
                ValueError,
                KeyError,
                IndexError,
                TypeError,
                ValidationError,
            ) as err:
                results[vote] = {"status": "pending", "reason": str(err), "request": k}
                if attempt == 0:
                    b = dict(bodies[k])
                    b["messages"] = [
                        *b["messages"],
                        {
                            "role": "user",
                            "content": f"Retry the original task. Previous response failed validation: {str(err)[:1600]}",
                        },
                    ]
                    # Give the repair its own cache key and retain the original ballot ID.
                    rid = digest([k, b])
                    repairs[rid], repaired_lookup[rid] = b, vote
        bodies, lookup = repairs, repaired_lookup
    return results


def messages(stage, ballot, docs):
    """Read the common and stage prompts; return system and user messages enclosing ballot metadata and sources.
    Used by:
      4_analysis/utilities/vote_requests.py: evidence_tasks"""
    return [
        {"role": "system", "content": text("codebook") + "\n\n" + text(stage)},
        {
            "role": "user",
            "content": json.dumps(
                {"ballot": ballot, "sources": docs}, ensure_ascii=False
            ),
        },
    ]


def settings(stage):
    """Parse CLI flags, read the route for stage and return both after checking provider, queue and price settings.
    Used by:
      4_analysis/1_vote_identification/01_screen.py: CLI
      4_analysis/1_vote_identification/02_propose.py: CLI
      4_analysis/1_vote_identification/03_judge.py: CLI"""
    # Read the config path, mutually exclusive execution flags and sample choice.
    p = parser(stage)
    p.add_argument("--config", type=Path, required=True)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument(
        "--resume", action="store_true", help="Submit or collect outstanding calls"
    )
    mode.add_argument("--dry-run", action="store_true")
    p.add_argument("--pilot", action="store_true")
    args = p.parse_args()
    # Reject unsupported provider/queue combinations and invalid cost or context limits.
    route = read(args.config)[stage]
    if route["provider"] not in PROVIDERS or route["mode"] not in {
        "batch",
        "flex",
        "sync",
    }:
        p.error("Unsupported provider or mode")
    if (
        route["mode"] == "batch"
        and route["provider"] == "openrouter"
        or route["mode"] == "flex"
        and route["provider"] != "openai"
    ):
        p.error("Unsupported provider and queue combination")
    if (
        min(route["input_rate"], route["output_rate"]) < 0
        or route["packet_chars"] < 1000
        or route["output_limit"] < 1
    ):
        p.error("Invalid rate, packet size or token cap")
    return args, route


def load_packet(run, inv, vote):
    """Read the frozen packet for vote under run and verify its digest against inv.
    Used by:
      4_analysis/1_vote_identification/01_screen.py: screen
      4_analysis/1_vote_identification/02_propose.py: propose
      4_analysis/1_vote_identification/03_judge.py: judge"""
    # Check that the on-disk packet matches the frozen inventory hash.
    packet = read(run / "packets" / (inv["ballots"][vote]["packet"] + ".json"))
    if digest(packet) != inv["ballots"][vote]["packet"]:
        raise ValueError(f"Packet hash mismatch: {vote}")
    return packet


def evidence_tasks(stage, args, route, packets, extras, states, accounting):
    """Build requests from ballot packets and metadata; on resume extract oversized sources, update accounting and mark pending states.
    Used by:
      4_analysis/1_vote_identification/01_screen.py: screen
      4_analysis/1_vote_identification/02_propose.py: propose
      4_analysis/1_vote_identification/03_judge.py: judge"""
    # 1. Split only oversized sources, retaining source IDs and 200 characters of overlap.
    chunks = {}
    for vote, docs in packets.items():
        if sum(len(x) for x in docs.values()) > route["packet_chars"]:
            for name, content in docs.items():
                size = route["packet_chars"]
                for pos in range(0, len(content), size):
                    chunk = {name: content[max(0, pos - 200) : pos + size]}
                    label = f"{vote}/{name}/{pos}"
                    chunks[label] = (messages("extract", extras[vote], chunk), chunk)
    cache = args.run_dir.parent / "call_cache"
    # 2. Estimate or collect segment-level evidence before building ballot-level requests.
    extracts = (
        resolve(chunks, Extract, route, cache, args.resume, accounting)
        if chunks
        else {}
    )
    tasks = {}
    for vote, docs in packets.items():
        # Keep pending extracts visible and check the combined evidence fits the configured budget.
        parts = [k for k in chunks if k.startswith(vote + "/")]
        evidence = docs
        if parts:
            if args.resume and any(
                extracts.get(k, {}).get("status") != "done" for k in parts
            ):
                states[vote] = {
                    "status": "pending",
                    "reason": "Evidence extraction pending",
                }
                continue
            evidence = {
                k: extracts[k]["value"]["passages"] for k in parts if k in extracts
            }
            if (
                len(json.dumps(evidence, ensure_ascii=False))
                > route["packet_chars"] * 1.5
            ):
                states[vote] = {
                    "status": "pending",
                    "reason": "Extracts exceed configured context budget",
                }
                continue
        # Pair the rendered request with its original source text for quote validation.
        tasks[vote] = (messages(stage, extras[vote], evidence), docs)
    return tasks


def save_stage(root, stage, inv, previous, route, accounting, states, tasks, completed):
    """Fill outstanding task statuses and replace the stage JSON under root with records, usage and input fingerprints.
    Used by:
      4_analysis/1_vote_identification/01_screen.py: screen
      4_analysis/1_vote_identification/02_propose.py: propose
      4_analysis/1_vote_identification/03_judge.py: judge"""
    # Mark outstanding calls as queued; replace the stage ledger with input and template fingerprints.
    for vote in tasks:
        states[vote] = completed.get(
            vote, {"status": "pending", "reason": "Request queued"}
        )
    save(
        root / f"{stage}.json",
        {
            "inventory": digest(inv),
            "parent": digest(previous),
            "route": route,
            "usage": accounting,
            "records": states,
            "prompt": digest([text("codebook"), text(stage), text("extract")]),
        },
    )
