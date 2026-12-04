"""Submit or collect OpenAI-compatible requests from the numbered classification scripts.
Uses the analysis uv environment and a provider key on live calls. Request hashes key
responses and batch ledgers under call_cache. Collection updates those local files."""

import json
import os

from instructor import Mode
from instructor.processing.response import handle_response_model
from openai import OpenAI

from .vote_files import digest, read, save, write

PROVIDERS = {
    "openai": ("OPENAI_API_KEY", "https://api.openai.com/v1"),
    "groq": ("GROQ_API_KEY", "https://api.groq.com/openai/v1"),
    "openrouter": ("OPENROUTER_API_KEY", "https://openrouter.ai/api/v1"),
}


def request_body(schema, messages, route):
    """Return an Instructor strict-schema request from schema, messages and the model route.
    Used by:
      4_analysis/utilities/vote_requests.py: resolve"""
    # Generate the provider schema, apply the model and output limit, and select flex when configured.
    _, body = handle_response_model(schema, mode=Mode.JSON_SCHEMA, messages=messages)
    body.update(model=route["model"], max_completion_tokens=route["output_limit"])
    if route["mode"] == "flex":
        body["service_tier"] = "flex"
    return body


def dispatch(root, bodies, route):
    """Return available responses for bodies on route; update the cache and submit outstanding requests only when called.
    Used by:
      4_analysis/utilities/vote_requests.py: resolve"""
    dest = root / "responses"

    def path(k):
        """Return the local response filename for request hash k.
        Used by:
          4_analysis/utilities/vote_transport.py: dispatch"""
        return dest / f"{k}.json"

    # 1. Check the cache before opening a provider client with SDK retries disabled.
    todo = {k: b for k, b in bodies.items() if not path(k).exists()}
    if todo:
        env, url = PROVIDERS[route["provider"]]
        client = OpenAI(
            api_key=os.environ[env], base_url=url, max_retries=0, timeout=600
        )
        if route["mode"] == "batch":
            # Collect existing jobs first, including those submitted for a smaller pilot.
            active = set()
            for ledger in sorted((root / "jobs").glob("*.json")):
                members = read(ledger)["members"]
                if todo.keys() & set(members):
                    batch(client, root, dict.fromkeys(members), dest)
                    active.update(members)
            # Batch outstanding hashes in reproducible groups of up to 100 requests.
            keys = sorted(todo.keys() - active)
            for start in range(0, len(keys), 100):
                group = keys[start : start + 100]
                if not any(k in todo for k in group):
                    continue
                batch(client, root, {k: bodies[k] for k in group}, dest)
        else:
            # For synchronous routes, save each successful reply before starting the next request.
            for k, b in todo.items():
                response = client.chat.completions.create(**b)
                save(path(k), response.model_dump(mode="json"))
    # Return only responses that have reached disk.
    return {k: read(path(k)) for k in bodies if path(k).exists()}


def batch(client, root, group, dest):
    """Use client to submit or poll group; persist its job ledger under root and collected responses under dest.
    Used by:
      4_analysis/1_vote_identification/test_pipeline.py: test_validation_failure_and_partial_batch
      4_analysis/utilities/vote_transport.py: dispatch"""
    # 2. Locate the saved job by its member hashes; resume it or create its JSONL upload.
    token = digest(sorted(group))
    ledger = root / "jobs" / f"{token}.json"
    if ledger.exists():
        job = client.batches.retrieve(read(ledger)["id"])
    else:
        payload = root / "jobs" / f"{token}.jsonl"
        write(
            payload,
            "".join(
                json.dumps(
                    {
                        "custom_id": k,
                        "method": "POST",
                        "url": "/v1/chat/completions",
                        "body": b,
                    }
                )
                + "\n"
                for k, b in group.items()
            ),
        )
        # Upload the request file, start a 24-hour job and persist its ID before polling.
        with payload.open("rb") as f:
            upload = client.files.create(file=f, purpose="batch")
        job = client.batches.create(
            input_file_id=upload.id,
            endpoint="/v1/chat/completions",
            completion_window="24h",
        )
        save(ledger, {"id": job.id, "input": upload.id, "members": sorted(group)})
    # Leave in-flight jobs queued for the next invocation.
    if job.status not in {"completed", "expired", "failed", "cancelled"}:
        print(f"Batch {job.id}: {job.status}. Resume this stage to collect.")
        return
    # 3. Collect result and error streams by request ID; mark missing terminal responses for repair.
    for remote in (job.output_file_id, job.error_file_id):
        if remote:
            for line in client.files.content(remote).text.splitlines():
                row = json.loads(line)
                k = row["custom_id"]
                if k not in group:
                    raise ValueError(f"Unknown batch response {k}")
                response = row.get("response") or {}
                save(
                    dest / f"{k}.json",
                    response.get("body") or {"error": row.get("error") or job.status},
                )
    for k in group:
        path = dest / f"{k}.json"
        if not path.exists():
            save(
                path, {"error": f"Job {job.id} ended {job.status} without this result"}
            )
