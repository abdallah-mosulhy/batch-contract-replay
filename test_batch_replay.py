import io
import json
import unittest
from unittest.mock import patch

from batch_replay import replay, review_cover, validator
from test_batch_decode import chat, message, response


def envelope(key, body):
    return json.dumps(
        {"custom_id": key, "response": {"status_code": 200, "body": body}}
    ).encode()


def run(values, before, after):
    stream = io.BytesIO(
        b"\n".join(
            envelope("test-" + str(i), chat(json.dumps(v))) for i, v in enumerate(values)
        )
    )
    return replay(stream, before, after)


class Replay(unittest.TestCase):
    def test_no_rows(self):
        with self.assertRaises(ValueError):
            replay(io.BytesIO(b"\n"), {}, {})

    def test_four_transitions(self):
        r = run(
            [5, 1, 12, "private"],
            {"type": "integer", "maximum": 10},
            {"type": "integer", "minimum": 3},
        )
        self.assertEqual(
            [x["status"] for x in r["rows"]],
            ["kept", "regressed", "recovered", "still_invalid"],
        )
        self.assertEqual(r["compared"], 4)
        self.assertEqual(r["excluded"], 0)
        self.assertNotIn("private", json.dumps(r))
        self.assertNotIn("test-", json.dumps(r))
        self.assertEqual(r["review"], [{"line": 2, "new_rules": [1]}])

    def test_same_id_across_success_and_error(self):
        stream = io.BytesIO(
            b"\n".join(
                [
                    envelope("A", chat("42")),
                    b"",
                    b'{"custom_id":"A","error":{}}',
                    envelope("B", chat("{}")),
                ]
            )
        )
        r = replay(stream, {}, {"type": "object"})
        self.assertEqual(r["counts"], {"duplicate_id": 2, "kept": 1})
        self.assertEqual(r["rows"][-1]["line"], 4)
        self.assertEqual(r["after_rules"], [])
        self.assertEqual(r["review"], [])

    def test_bad_results_are_excluded_from_denominator(self):
        stream = io.BytesIO(
            b"\n".join(
                [
                    envelope("a", response(message('{"x":'), status="incomplete")),
                    envelope("b", chat('{"x":')),
                    b"{",
                    b"",
                    envelope("c", chat('{"x":1}')),
                ]
            )
        )
        r = replay(stream, {}, {"type": "object"})
        self.assertEqual((r["records"], r["compared"], r["excluded"]), (4, 1, 3))
        self.assertEqual(
            r["counts"],
            {"incomplete": 1, "invalid_json": 1, "invalid_line": 1, "kept": 1},
        )

    def test_rule_cover_prefers_one_line_over_two(self):
        schema = {"properties": {"x": {"type": "integer"}, "y": {"type": "string"}}}
        r = run([{"x": False}, {"x": "wrong", "y": 3}, {"y": 1}], {}, schema)
        self.assertEqual(r["review"], [{"line": 2, "new_rules": [1, 2]}])
        self.assertEqual(r["regression_counts"], {"1": 2, "2": 2})

    def test_keyword_locations_do_not_include_instance_fields(self):
        r = run([{"secret-field": "value"}], {}, {"additionalProperties": False})
        self.assertNotIn("secret-field", json.dumps(r))
        self.assertEqual(r["after_rules"][0]["schema_pointer"], "/additionalProperties")

    def test_escaped_schema_pointer(self):
        r = run([{"a~/b": 1}], {}, {"properties": {"a~/b": {"type": "string"}}})
        self.assertEqual(r["after_rules"][0]["schema_pointer"], "/properties/a~0~1b/type")

    def test_repeated_failures_in_array_count_once_per_record(self):
        r = run([[1, 2, 3]], {}, {"items": {"type": "string"}})
        self.assertEqual(r["regression_counts"], {"1": 1})

    def test_greedy_cover_tie_breaks_and_excludes_old_failures(self):
        rows = [
            {"line": 2, "status": "regressed", "after": [1, 3]},
            {"line": 1, "status": "regressed", "after": [1, 2]},
            {"line": 3, "status": "still_invalid", "after": [4, 5, 6]},
        ]
        self.assertEqual(
            review_cover(rows),
            [{"line": 1, "new_rules": [1, 2]}, {"line": 2, "new_rules": [3]}],
        )

    def test_fragment_reference(self):
        schema = {"$defs": {"n": {"type": "integer"}}, "$ref": "#/$defs/n"}
        self.assertEqual(run([1, "x"], {}, schema)["counts"], {"kept": 1, "regressed": 1})

    def test_external_or_missing_references_do_not_fetch(self):
        with patch("socket.socket.connect", side_effect=AssertionError("network")):
            with self.assertRaises(ValueError):
                validator({"$defs": {"x": {"$ref": "https://example.invalid/other"}}})
            with self.assertRaises(ValueError):
                run([1], {}, {"$ref": "#/absent"})

    def test_invalid_schema(self):
        with self.assertRaises(ValueError):
            validator({"type": "not-a-type"})

    def test_no_silent_truncation(self):
        with patch("batch_replay.MAX_ROWS", 1), self.assertRaises(ValueError):
            run([1, 2], {}, {})


if __name__ == "__main__":
    unittest.main()
