"""Test vote keys, evidence validation, agreement, publication and batch recovery offline.
Run in this folder: uv run --locked python -m unittest -v. Uses the shared uv project,
route configuration and synthetic ballot records. All test exports go to temporary directories."""

import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

# Direct execution needs the analysis root on the import path for shared utilities.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from importlib import import_module

from utilities.vote_files import MODULE, digest, indexed, read, rows, save
from utilities.vote_requests import resolve, validate
from utilities.vote_schemas import Decision, Extract
from utilities.vote_transport import batch

# Import the five numbered workflows without invoking their CLI blocks.
screening = import_module("01_screen")
proposal = import_module("02_propose")
judging = import_module("03_judge")
assess = import_module("04_assess_agreement").assess
publish = import_module("05_publish").publish


class PipelineTest(unittest.TestCase):
    def test_vote_keys_and_shared_booklet_screen(self):
        """Check fractional vote IDs and isolation of neighbouring ballots using in-memory examples."""
        # 1. Verify canonical vote keys, then check the shared-booklet source restriction.
        with self.assertRaisesRegex(ValueError, "Duplicate vote"):
            indexed([{"anr": "662"}, {"anr": "662.00"}])
        self.assertEqual(len(indexed([{"anr": "682.1"}, {"anr": "682.2"}])), 2)
        docs = {
            "legal": "Vote A law",
            "description": "Vote A summary",
            "shared_booklet": "Vote B campaign",
        }
        self.assertEqual(
            screening.screen_sources(docs),
            {"legal": docs["legal"], "description": docs["description"]},
        )

    def test_bad_quote_gets_one_repair(self):
        """Exercise one invalid quotation and its repair using a temporary cache and a simulated provider."""
        # 2. Use the configured schema with a mock response and a temporary request cache.
        route = read(MODULE / "routes.groq-batch.json")["propose"]
        tasks = {
            "517.00": (
                [{"role": "user", "content": "fixture"}],
                {"legal": "Verified passage."},
            )
        }
        calls = []

        def respond(root, bodies, route):
            """Record the attempt and return an invalid first quote followed by a verified quote for each request."""
            # Record the request hash and encode one deliberately wrong quote on the first attempt.
            calls.append(list(bodies))
            quote = "Invented passage." if len(calls) == 1 else "Verified passage."
            payload = json.dumps({"passages": [{"source": "legal", "quote": quote}]})
            return {
                k: {
                    "choices": [
                        {"finish_reason": "stop", "message": {"content": payload}}
                    ]
                }
                for k in bodies
            }

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("utilities.vote_requests.dispatch", side_effect=respond),
            redirect_stdout(StringIO()),
        ):
            results = resolve(tasks, Extract, route, Path(tmp), True)
        # Check that validation succeeded on a distinct second request.
        self.assertEqual(results["517.00"]["status"], "done")
        self.assertEqual(len(calls), 2)
        self.assertNotEqual(calls[0], calls[1])

    def test_classify_assess_review_publish(self):
        """Run three fixture ballots through the numbered workflows, then check review and release guards."""
        # 3. Stage immutable fixture packets, historical decisions and a synthetic run in a temporary directory.
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
            run = Path(tmp) / "run"
            ids = ["517.00", "662.00", "693.00"]
            sample = {k: {"anr": k, "date": "2026-01-01", "title": k} for k in ids}
            for b in sample.values():
                packet = {
                    **b,
                    "sources": {
                        "legal": "A source quotation.",
                        "booklet": "Evidence and context.",
                    },
                    "missing": [],
                }
                b["packet"] = digest(packet)
                save(run / "packets" / (b["packet"] + ".json"), packet)
            hist = {
                "517.00": {"relevant": "0"},
                "662.00": {
                    "relevant": "1",
                    "prohaven_side": "YES",
                    "prohaven_side_alt": "",
                    "manual_override": "1",
                },
            }
            inv = {
                "ballots": sample,
                "pilot": ids,
                "historical": hist,
                "main": ["662.00"],
                "domestic": [],
                "screens": {
                    "517.00": {"screen_pass": "False"},
                    "662.00": {"screen_pass": "True"},
                },
                "detailed": {k: {"FINAL_relevant": str(k == "662.00")} for k in hist},
            }
            save(run / "inventory.json", inv)
            root = run / "full"
            args = SimpleNamespace(run_dir=run, pilot=False, resume=True)
            config = read(MODULE / "routes.groq-batch.json")

            def answer(cache, bodies, route):
                """Return deterministic screen, proposal or judge responses for the three fixture ballots."""
                answers = {}
                # Read requests out of order, encode their stage-specific fixture replies and keep request IDs.
                for k, b in reversed(list(bodies.items())):
                    packet = json.loads(b["messages"][1]["content"])
                    vote = packet["ballot"]["anr"]
                    schema = b["response_format"]["json_schema"]["name"]
                    if schema == "Screen":
                        obj = {"flag": vote != "517.00", "rationale": "Fixture screen"}
                    else:
                        obj = {
                            "decision": "exclude" if vote == "662.00" else "include",
                            "channel": "cross-border ownership",
                            "rationale": "Fixture decision",
                            "actors": "investors",
                            "policy_type": "CORPORATE",
                            "evidence": [
                                {"source": "legal", "quote": "A source quotation."}
                            ],
                            "contrary_evidence": [],
                            "external_pressure": False,
                            "law_side": "YES",
                            "fallback_side": "NA",
                            "baseline": "law_in_force",
                        }
                        if schema == "Judgment":
                            obj["assessment_of_proposal"] = (
                                "Checked the cited provision."
                            )
                    answers[k] = {
                        "choices": [
                            {
                                "message": {"content": json.dumps(obj)},
                                "finish_reason": "stop",
                            }
                        ]
                    }
                return answers

            # Drive the three numbered stages against the mock, then verify the assessed sample and missing baseline.
            with patch("utilities.vote_requests.dispatch", side_effect=answer):
                for step in (screening.screen, proposal.propose, judging.judge):
                    step(args, config[step.__name__], inv, root)
            data = assess(run)
            self.assertEqual([x["new_main"] for x in data], ["False", "False", "True"])
            self.assertEqual(data[2]["coverage"], "new_only")
            self.assertEqual(data[1]["old_fallback_side"], "")
            report = (root / "agreement/model/agreement_report.md").read_text()
            self.assertIn("Removed (1)", report)
            self.assertIn("517.00", report)
            # Write a dated adjudication, require a fresh assessment, and check the resulting release.
            review = run / "reviews.csv"
            review.write_text(
                "anr,decision,side,baseline,reviewer,date,reason\n662,include,YES,forced_alternative,Urs,2026-12-03,Verified fallback\n"
            )
            with self.assertRaises(FileNotFoundError):
                publish(run, review, "test", run / "released")
            assess(run, reviews=review)
            publish(run, review, "test", run / "released")
            published = rows(run / "released/vote_register_test.csv")
            self.assertEqual(published[1]["baseline"], "forced_alternative")
            self.assertEqual(published[1]["shortlist"], "1")
            review.write_text(
                review.read_text().replace("Verified fallback", "Updated decision note")
            )
            with self.assertRaises(ValueError):
                publish(run, review, "test", run / "released")

    def test_validation_failure_and_partial_batch(self):
        """Check provider errors and partial collection of an expired synthetic batch in a temporary folder."""
        # 4. Check an expired API reply and simulate one completed row from a two-row batch.
        with self.assertRaises(ValueError):
            validate(Decision, {"error": "expired"}, {})
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            group = {"a": {}, "b": {}}
            save(
                root / "jobs" / (digest(sorted(group)) + ".json"),
                {"id": "job", "members": list(group)},
            )
            client = Mock()
            client.batches.retrieve.return_value = SimpleNamespace(
                id="job", status="expired", output_file_id="file", error_file_id=None
            )
            client.files.content.return_value.text = json.dumps(
                {"custom_id": "b", "response": {"body": {"choices": []}}}
            )
            # Collect both outcomes and check the existing job was reused.
            batch(client, root, group, root / "responses")
            self.assertIn("error", read(root / "responses/a.json"))
            self.assertEqual(read(root / "responses/b.json"), {"choices": []})
            client.batches.create.assert_not_called()


if __name__ == "__main__":
    # Discover and run the offline tests.
    unittest.main()
