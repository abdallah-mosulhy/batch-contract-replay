"""End-to-end checks on generated fixtures with no provider access."""

import io
import json
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from batch_decode import load_json
from batch_replay import replay, review_cover
from batch_view import render
from test_batch_decode import chat
from test_batch_replay import envelope


def invoke(*args):
    return subprocess.run([sys.executable, "replay_cli.py", *args], capture_output=True)


class Command(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="replay-")
        self.addCleanup(directory.cleanup)
        self.archive = Path(directory.name) / "private-archive.jsonl"
        self.schema = Path(directory.name) / "schema.json"
        self.schema.write_text("{}", encoding="utf-8")

    def test_golden_demo_exit_and_cover(self):
        cmd = invoke("sample.jsonl", "before.json", "after.json", "--json")
        self.assertEqual(cmd.returncode, 1)
        self.assertFalse(cmd.stderr)
        report = json.loads(cmd.stdout)
        self.assertEqual(report["compared"], 7)
        self.assertEqual([r["line"] for r in report["review"]], [5, 6])
        self.assertEqual(report["counts"]["regressed"], 4)
        self.assertEqual(report["counts"]["recovered"], 1)
        self.assertEqual(report["counts"]["truncated"], 1)

    def test_plain_and_strict_policy(self):
        self.archive.write_bytes(envelope("test", chat("true")) + b"\nnot-json")
        args = (self.archive, self.schema, self.schema)
        self.assertEqual(invoke(*args).returncode, 0)
        self.assertEqual(invoke(*args, "--strict").returncode, 1)
        self.archive.write_bytes(envelope("x", chat("1")))
        self.assertEqual(invoke(*args, "--strict").returncode, 0)
        self.schema.write_text("false", encoding="utf-8")
        self.assertEqual(invoke(*args).returncode, 0)
        self.assertEqual(invoke(*args, "--strict").returncode, 1)

    def test_no_eligible_output_fails(self):
        self.archive.write_bytes(envelope("private", chat("", reason="length")))
        self.assertEqual(invoke(self.archive, self.schema, self.schema).returncode, 1)

    def test_schema_or_archive_errors(self):
        self.archive.write_bytes(b"")
        args = (self.archive, self.schema, self.schema)
        self.assertEqual(invoke(*args).returncode, 2)
        for invalid in [
            b'{"private-key": NaN}',
            b'{"$ref":"https://example.invalid/schema"}',
            b"\xff",
            b'{"broken":',
            b'{"type":"secret-type"}',
        ]:
            self.schema.write_bytes(invalid)
            cmd = invoke(*args)
            self.assertEqual(cmd.returncode, 2)
            for term in (b"Traceback", b"private", b"example.invalid", b"secret-type"):
                self.assertNotIn(term, cmd.stderr)

    def test_payload_and_custom_id_excluded(self):
        self.archive.write_bytes(
            envelope("private-id", chat('{"private-key":"private-value"}'))
        )
        self.schema.write_text(
            '{"properties":{"private-key":{"type":"integer"}}}', encoding="utf-8"
        )
        for flags in (["--json", "--hide-paths"], ["--html", "--hide-paths"], []):
            cmd = invoke(self.archive, self.schema, self.schema, *flags)
            self.assertEqual(cmd.returncode, 0)
            for term in (b"private-id", b"private-key", b"private-value", b"private-archive"):
                self.assertNotIn(term, cmd.stdout + cmd.stderr)

    def test_generated_html_and_safe_embedding(self):
        key = "</script><div id='not-markup'>&"
        self.schema.write_text(
            json.dumps({"properties": {key: {"type": "number"}}}), encoding="utf-8"
        )
        self.archive.write_bytes(envelope("secret", chat(json.dumps({key: "nope"}))))
        cmd = invoke(self.archive, self.schema, self.schema, "--html")
        self.assertEqual(cmd.returncode, 0)
        self.assertNotIn(b"<div id='not-markup'", cmd.stdout)
        self.assertIn(b"\\u003c", cmd.stdout)
        self.assertEqual(cmd.stdout.count(b"</script>"), 2)

    def test_downloadable_example_matches_its_sources(self):
        from replay_cli import read_contract

        with open("sample.jsonl", "rb") as stream:
            report = replay(
                stream, read_contract(Path("before.json")), read_contract(Path("after.json"))
            )
        report["example"] = True
        self.assertEqual(render(report), Path("index.html").read_text(encoding="utf-8"))


class Reliability(unittest.TestCase):
    def test_fractional_multiples_and_integral_decimal(self):
        values = ["0.30", "0.30000000000000000001", "5.00", "1e-20"]
        raw = b"\n".join(envelope(str(i), chat(v)) for i, v in enumerate(values))
        result = replay(io.BytesIO(raw), {}, load_json('{"multipleOf":0.1}'))
        self.assertEqual(
            [r["status"] for r in result["rows"]], ["kept", "regressed", "kept", "regressed"]
        )
        result = replay(io.BytesIO(raw), {}, {"type": "integer"})
        self.assertEqual(result["counts"]["kept"], 1)
        self.assertEqual(result["rows"][2]["status"], "kept")

    def test_hidden_schema_paths_keep_rule_identity(self):
        raw = envelope("one", chat('{"x":false,"y":false}'))
        schema = {"properties": {k: {"type": "integer"} for k in "xy"}}
        report = replay(io.BytesIO(raw), {}, schema, hide_paths=True)
        self.assertTrue(report["paths_hidden"])
        self.assertEqual(report["review"][0]["new_rules"], [1, 2])
        self.assertTrue(all(r["schema_pointer"] is None for r in report["after_rules"]))

    def test_schema_keywords_can_be_payload_property_names(self):
        raw = envelope("x", chat('{"$ref":"ok"}'))
        schema = {"properties": {"$ref": {"type": "string"}}}
        self.assertEqual(replay(io.BytesIO(raw), {}, schema)["counts"], {"kept": 1})

    def test_greedy_heap_matches_independent_selection(self):
        rng = random.Random(441)
        for _ in range(120):
            rows = [
                {
                    "status": "regressed",
                    "line": n + 1,
                    "after": rng.sample(range(1, 20), rng.randint(1, 7)),
                }
                for n in range(rng.randint(2, 45))
            ]
            covered = set()
            expected = []
            while True:
                line = max(rows, key=lambda row: len(set(row["after"]) - covered))
                added = set(line["after"]) - covered
                if not added:
                    break
                expected.append({"line": line["line"], "new_rules": sorted(added)})
                covered.update(added)
            self.assertEqual(review_cover(rows), expected)


if __name__ == "__main__":
    unittest.main()
