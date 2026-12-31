import json
import unittest

from batch_decode import decode


def record(body, code=200):
    raw = json.dumps(
        {"custom_id": "internal-code", "response": {"status_code": code, "body": body}}
    )
    return decode(7, raw.encode())


def message(text):
    return {
        "type": "message",
        "role": "assistant",
        "content": [{"type": "output_text", "text": text}],
    }


def response(*items, status="completed", **data):
    return {"object": "response", "status": status, "output": items, **data}


def chat(content, reason="stop", **data):
    item = {
        "message": {"role": "assistant", "content": content, **data},
        "finish_reason": reason,
    }
    return {"object": "chat.completion", "choices": [item]}


class Decode(unittest.TestCase):
    def test_response_after_reasoning(self):
        r = record(response({"type": "reasoning"}, message('{"a":1}')))
        self.assertEqual((r.status, r.value, r.line), ("ready", {"a": 1}, 7))

    def test_no_content_or_id_in_repr(self):
        r = record(chat('"private-payload"'))
        self.assertNotIn("internal-code", repr(r))
        self.assertNotIn("private-payload", repr(r))

    def test_truncation_precedes_json_parsing(self):
        result = record(
            response(
                message('{"a":'),
                status="incomplete",
                incomplete_details={"reason": "max_output_tokens"},
            )
        )
        self.assertEqual(result.status, "truncated")
        self.assertEqual(record(chat("{}", "length")).status, "truncated")

    def test_filter_and_refusal(self):
        m = message("{}")
        m["content"].append({"type": "refusal", "refusal": "redacted"})
        self.assertEqual(record(response(m)).status, "refusal")
        self.assertEqual(record(chat("no", refusal="refused")).status, "refusal")
        self.assertEqual(record(chat(None, "content_filter")).status, "filtered")

    def test_message_status_checked_separately(self):
        self.assertEqual(
            record(response(dict(message("{}"), status="incomplete"))).status,
            "incomplete",
        )

    def test_no_arbitrary_concatenation(self):
        self.assertEqual(
            record(response(message("{"), message("}"))).status, "ambiguous_output"
        )
        b = chat("1")
        b["choices"] *= 2
        self.assertEqual(record(b).status, "multiple_choices")

    def test_tool_only(self):
        self.assertEqual(record(response({"type": "function_call"})).status, "tool_call")
        self.assertEqual(record(chat(None, "tool_calls")).status, "tool_call")

    def test_invalid_json_and_bad_numbers(self):
        for value in ("NaN", "1e400", "{}{}", '{"a":1,"a":1}', "~~~json\n{}\n~~~"):
            self.assertEqual(record(chat(value)).status, "invalid_json")

    def test_json_null_is_valid(self):
        self.assertEqual(record(chat("null")).status, "ready")

    def test_transport_error_precedes_body(self):
        self.assertEqual(record(chat("{}"), 429).status, "http_error")
        self.assertEqual(decode(1, b'{"custom_id":"x","error":{}}').status, "batch_error")
        self.assertEqual(record(response(status="failed")).status, "response_failed")

    def test_malformed_envelopes(self):
        self.assertEqual(decode(1, b"\xff").status, "invalid_line")
        self.assertEqual(decode(1, b"{}").status, "missing_id")
        self.assertEqual(record({}).status, "unsupported")
        self.assertEqual(record(response(None)).status, "invalid_envelope")
        self.assertEqual(record(chat(""), True).status, "invalid_envelope")


if __name__ == "__main__":
    unittest.main()
