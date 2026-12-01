# Decision Ledger
### An offline handoff check inspired by OpenCrawl

When search returns an old decision, a confirmed revision, and a newer quote of the old one, a reader needs to know **which decision still applies and why**. This CLI audits explicitly annotated source passages and reports the current value with its revision chain. It keeps tentative proposals and quotations out of that chain. If evidence is incomplete or conflicts, it abstains.

**Demo:** a local development port changed from 8000 to 8100. A newer quote still says 8000, and a separate proposal mentions 8200. The valid local result is **8100**, with both original passages cited; staging remains **8000**.

```bash
python decision_ledger.py passages.json --repo northstar-api --scope local --key http-port
python decision_ledger.py passages.json --repo northstar-api --scope staging --key http-port --json
python -m unittest -v
```

Requires Python 3.10 or later. No packages, account, keys, or network required. [View the actual CLI output](demo.txt).

## How it works

1. The input is a local JSON array of passages that a reviewer has labeled. In this demo every passage ID and quote is synthetic.
2. The ledger partitions decisions by **repository, environment/scope and key**. On a confirmed revision, it checks the older reference, old value, timestamps and scope before connecting the two sources.
3. A unique terminal decision without unresolved edges results in `current`. If an accepted decision has been superseded, the warning carries both passage IDs and quotes. Missing predecessors, unmatched old values, competing branches, or two independent decision heads trigger `ambiguous`. When revisions fork, the report exposes every valid branch's terminal decision as a candidate, rather than favoring whichever revision arrived first. Mentions without a decision return `unknown`.

### Input shape

All passages require string `id`, `repo`, `scope`, `key`, `time`, `kind` (`decision`, `revision`, `proposal`, `quotation` or `observation`), `value` and source `text`. A `revision` adds `replaces` (the acknowledged predecessor ID) and `previous_value`. Timestamps use `YYYY-MM-DDTHH:MM:SS` with an explicit `Z` or `±HH:MM` offset and an optional 1–6 digit fractional second. Values and selectors are treated as exact strings, not synonyms. Repositories, scopes and times must be reviewed when the records are prepared.

Exit codes: `0` current; `1` unknown or ambiguous; `2` invalid input. JSON output includes candidate passages and review reasons and is suitable for CI or another tool.

## Where this fits

[OpenCrawl already searches team history and fetches original passages](https://docs.getopencrawl.com/for-agents/); it can already be used to locate and cite revised decisions. This is a separate proof of concept for a deterministic guardrail **after retrieval and review**, not a replacement for native search or an assertion that OpenCrawl lacks this capability. A fair evaluation would compare human or agent reading of the same native search + fetched passages against the reviewed ledger, scoring values, abstentions and citations. Only synthetic CLI behavior is demonstrated here; there is no live OpenCrawl integration or performance claim.

The first version does not infer intent, author authority, or trust from text; reviewers must label explicit approvals correctly. An omitted decision cannot be discovered by this CLI. Corrections outside the supplied scope are never inferred. No source annotations, logs, or example text here came from an actual user workspace.
