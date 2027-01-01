# Batch Contract Replay · JSON Schema checks for OpenAI Batch outputs

**Will a new JSON Schema reject outputs you already have?** Replay a saved OpenAI Batch results file locally. See what breaks, keep refusals and truncations out of the denominator, and get a short list of source lines that cover every observed regression rule.

[Try the interactive report](https://abdallah-mosulhy.github.io/batch-contract-replay/) · [Download the example kit](https://github.com/abdallah-mosulhy/batch-contract-replay/releases/download/v1.0.0/batch-replay-example.zip) · [Python wheel](https://github.com/abdallah-mosulhy/batch-contract-replay/releases/download/v1.0.0/batch_contract_replay-1.0.0-py3-none-any.whl) · [العربية](README.ar.md) · [More examples](https://abdallah-mosulhy.github.io/kitfold-html/examples.html)

[![9 batch rows → Exclude 2 responses → 7 comparable rows](walkthrough.gif)](https://abdallah-mosulhy.github.io/batch-contract-replay/)

In the [nine-row synthetic example](sample.jsonl), seven responses are comparable. A refusal and a truncated response are excluded. Four previously valid records fail the new schema. **Reading lines 5 and 6 covers all four failing rule locations.**

| Output line | Newly failing rules |
| ---: | --- |
| 2 | enum |
| 4 | minLength, minimum |
| **5** | **enum, minLength, minimum** |
| **6** | **required** |

Open the report and remove line 5. Three rules lose coverage. Select the enum rule to see which other line could reproduce it. Choose a different review set or restore the suggestions.

![Interactive schema migration report showing the selected output lines and the four rules they cover](preview.png)

## Quick start

Python 3.10+ in a virtual environment. From a checkout, install the local project.

```sh
python -m pip install .
batch-contract-replay sample.jsonl before.json after.json
batch-contract-replay sample.jsonl before.json after.json --html > review.html
```

Open `review.html` in a browser. The example deliberately **exits with code 1** because it contains regressions. Reports are written even when the check fails. Use a UTF-8 capable shell for redirection. For a project checkout, `python replay_cli.py` also works once dependencies are installed.

For a release install, download the wheel and example ZIP above. Extract the ZIP and run the following from the folder containing the sample files, adjusting the wheel path if needed.

```sh
python -m pip install ./batch_contract_replay-1.0.0-py3-none-any.whl
batch-contract-replay sample.jsonl before.json after.json --json --hide-paths > report.json
```

The checker uses `jsonschema` and `referencing`. After installation, a replay needs no keys, provider access or model calls. It never resubmits requests.

## Read a real result file

Use the **output** JSONL, a baseline JSON Schema and a proposed JSON Schema for the same task. Pass the schema objects themselves, without an API request wrapper. Keep distinct contract families in separate replays.

```sh
batch-contract-replay results.jsonl old-schema.json new-schema.json --strict
batch-contract-replay results.jsonl old-schema.json new-schema.json --html --hide-paths > private-review.html
```

An input line is one Batch envelope. For example, this record contains a structured answer in a completed Responses message.

```json
{"custom_id":"fixture-a","response":{"status_code":200,"body":{"object":"response","status":"completed","output":[{"type":"message","role":"assistant","content":[{"type":"output_text","text":"{\"state\":\"ready\",\"priority\":3,\"tag\":\"blue\"}"}]}]}},"error":null}
```

- Supports `response` bodies with a completed assistant message and `chat.completion` bodies with a single stopped choice. Text must contain one complete JSON value. No Markdown cleanup or repair is attempted.
- Non-2xx responses, provider errors, incomplete responses, truncation, filtering, refusals, tool-only results, multiple choices, ambiguous message content and invalid JSON get separate exclusion codes. A refusal is never treated as a schema regression. A JSON `null` is a real value.
- Blank lines are skipped. Line numbers count **physical lines in this results file**. Output order can differ from request order. Every occurrence of a repeated recognized `custom_id` is excluded as `duplicate_id`, including a later success for a previously failed ID.
- The input file alone cannot reveal a request that never received a row. Use a reconciliation tool such as [batchline](https://github.com/Ayubjon/batchline) when you need to join requests and responses or identify missing results.

## Outcomes and CI

| Result | Before | After |
| --- | --- | --- |
| `kept` | Pass | Pass |
| `regressed` | Pass | Fail |
| `recovered` | Fail | Pass |
| `still_invalid` | Fail | Fail |

Only these four outcomes enter `compared`. A recovery does not cancel a regression. The default gate checks for newly rejected outputs. Use `--strict` if an already-invalid or excluded output should also fail the job.

| Exit | Meaning |
| --- | --- |
| 0 | At least one comparable record, no regressions and all selected checks passed |
| 1 | A regression, no comparable records, or a strict-mode failure |
| 2 | Invalid arguments, unreadable files, empty input, schema problem or exceeded limit |

A CI job can both retain an artifact and return the original gate result. This example uses a POSIX shell.

```sh
status=0
batch-contract-replay results.jsonl before.json after.json --html --hide-paths > review.html || status=$?
exit "$status"
```

### How review lines are chosen

For each regressed record, collect the distinct pairs of validation keyword and [schema evaluation path](https://python-jsonschema.readthedocs.io/en/stable/errors/). Pick the line that covers the most remaining pairs. Break ties by earliest line. Remove newly covered pairs and repeat. This deterministic greedy set cover does not guarantee a minimum-size list.

A repeated failure under `items` can count once for a record. Separate missing fields reported at the same `required` keyword count as one rule. Composite validators such as `anyOf` use their top-level error. The aim is to inspect an example per **rule**, not to represent every data variation.

The JSON output includes `counts`, `rows`, `before_rules`, `after_rules`, `regression_counts` and `review`. The two catalogs use separate, one-based IDs in first-observed order. `schema_pointer` escapes path components like JSON Pointer. Validation paths can traverse a resolved reference and need not be directly addressable in the original schema document. Hidden paths become `null` without collapsing distinct rule IDs. Report IDs can change when input order changes.

## Python API

```python
from pathlib import Path

from batch_replay import replay
from batch_view import render
from replay_cli import read_contract

with Path("sample.jsonl").open("rb") as results:
    report = replay(
        results,
        read_contract(Path("before.json")),
        read_contract(Path("after.json")),
        hide_paths=True,
    )

print([item["line"] for item in report["review"]])  # [5, 6]
Path("review.html").write_text(render(report), encoding="utf-8")
```

## Privacy and limits

Reports omit completion text, request bodies, custom IDs, instance paths and raw error messages. **Schema paths may contain field names.** Use `--hide-paths` before sharing reports that should omit them. Line numbers, rule keywords and counts can still reveal structure. The HTML is standalone and interactive. No completion values are needed to change the suggested list or export its line numbers.

- The CLI validates trusted local Draft 2020-12 schemas. It uses a registry without remote retrieval. Use local fragment references. Format assertions are disabled. This does not check whether a model provider accepts your schema.
- Up to 50,000 nonblank records, 256 MiB total, 8 MiB per physical line and 1 MiB per schema. Use IDs up to 1,024 characters. At most 512 validation errors per value per side and 256 distinct failing rules per side.
- The file parser rejects duplicate object keys and non-finite numbers. It parses JSON decimal literals as exact fractions and normalizes integral results to integers. Numeric literals are capped at 1,024 characters. For decimal or exponent notation the absolute adjusted decimal exponent is capped at 308.
- Replay measures compatibility **on these saved values**. It cannot predict how a new prompt, model or constrained decoder will respond, or prove universal compatibility. Review schema complexity before running large archives.

See the [Batch output format](https://developers.openai.com/api/docs/guides/batch) and [Structured Outputs guide](https://developers.openai.com/api/docs/guides/structured-outputs). Reports of incomplete responses appearing as validation failures in [openai-python #2486](https://github.com/openai/openai-python/issues/2486) and [#3263](https://github.com/openai/openai-python/issues/3263) motivated checking terminal status before parsing. This project consumes saved results and does not patch the SDK.

## Development

```sh
python build_viewer.py
python -m unittest -q
```

The build regenerates `batch_view.py` and the bundled example `index.html` from the viewer sources. Tests include CLI exits, decimal precision, local references, report escaping and 120 randomized comparisons with an independent greedy selector. Optional `node browser.cjs` uses Playwright with Chromium, Firefox and WebKit installed. Set `PYTHON` to the test interpreter if needed.

[MIT license](LICENSE)

## Related tools

- [Trace Token Check](https://github.com/abdallah-mosulhy/trace-token-check) — Find token totals counted in both a wrapper and its child calls.
- [Skill Eval Rescue](https://github.com/abdallah-mosulhy/skill-eval-rescue) — Catch missed skill requests and regressions hidden by averages.
