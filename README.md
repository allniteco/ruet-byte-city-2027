# Night Watch — RUET Byte City 2027, Mission 01

A real-time fraud decision service. It reads a night of banking events in order, compiles the fraud desk's
plain-English rules into the official rule language, evaluates them with history features, keeps the ledger,
and answers every event within the time limit.

- `GET /health` returns `{"status":"ok"}`
- `POST /decide` takes one event and returns its decision (or an error with one of the official codes)

Live: https://night-watch-production.up.railway.app

## Architecture

```
app/main.py        HTTP layer: raw-body JSON parsing, validation order, error envelope (FastAPI's 422 never leaks)
app/validation.py  strict per-type validation, normalized events, duplicate fingerprint
app/sequencer.py   per-session ordering: buffer, 1500 ms gap timeout, duplicates, STALE_SEQ, PAYLOAD_MISMATCH
app/engine.py      one Night per session: ledger (§10), holds and hourly capacity, freeze, verdicts, rule outcome
app/compiler.py    English rule text -> compiled AST (deterministic, cached by text)
app/evaluator.py   strict typed evaluation of the AST; facts read; decision aggregation
app/features.py    keyword table: event fields, built-ins, windowed history features over indexed history
```

- **One process, one worker, in-memory state.** Each session lives on the asyncio event loop; events are processed
  synchronously in sequence order, so no locks are needed. Results are cached by `(session, seq)`.
- **Sequencing.** An event ahead of the expected seq is buffered. If the gap is not filled within the session's
  `gap_timeout_ms` (measured with a monotonic clock from the first buffered arrival), processing skips to the
  earliest buffered seq; a late copy of a skipped seq gets `STALE_SEQ`. Duplicates of a pending event share one
  future; duplicates of a finished event get the cached response; a different payload for a used seq gets
  `PAYLOAD_MISMATCH`. Invalid events do not consume a seq; a `422 COMPILATION_FAILED` does and is cached.
- **Compiler.** Quoted literals are replaced by placeholders first, so their text never affects parsing. The
  outcome (decision, reason, freeze, stop) is found by phrase patterns; the remaining condition is split
  recursively on `both/either`, colon groups (`all of these: …`), parenthesised groups, `not`, and top-level
  conjunctions; each leaf is read as `fact op value` with a fact resolver built from the keyword table.
  Something the table does not define compiles to an unknown fact, which behaves as missing — it is never
  replaced by a similar-sounding fact. A text with no recognisable outcome fails, and the whole ruleset install
  fails atomically (a failed `SESSION_START` keeps config and accounts with only the default decision; a failed
  `RULES_UPDATE` keeps the previous ruleset).
- **Evaluation.** Enabled rules in `(priority, id)` order; strict types (booleans are not numbers); stop only when a
  stop rule matches. Facts reported are every fact read by all enabled rules, excluding `event.*`. Conflicting
  matches resolve to the strictest decision; reason codes come only from the matched rules with that decision,
  de-duplicated, NONE dropped when another reason exists (`aggregate()` in `evaluator.py`).
- **Features.** History is indexed by key (account, customer, card, device, payee); window queries bisect on the
  window start, so per-event cost stays flat over the night. Integer arithmetic only; Dhaka time for hours/dates.

## Assumptions (where the statement left room)

- Conflicting rule outcomes (organizer clarification): the strictest decision (DECLINE > HOLD > APPROVE) wins, and
  reason codes are only those of the matched rules producing it.
- Duplicates (organizer clarification): same session_id, seq and payload; only `received_at` may differ, so it is
  excluded from the fingerprint.
- A `SESSION_START` for a new session with `seq` other than 1 is `INVALID_FIELD`.
- Fields not documented for an event type are ignored.

## Run locally

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt -r requirements-dev.txt
.\.venv\Scripts\python -m uvicorn app.main:app --port 8000 --workers 1
.\.venv\Scripts\python -m pytest
```

Other checks:

```powershell
.\.venv\Scripts\python tests\external_night0.py http://localhost:8000      # replay Night 0 against a server
.\.venv\Scripts\python tests\bench.py                                      # latency + memory, in process
.\.venv\Scripts\python tests\corpus_check.py tests\data\codex_corpus.json  # compiler vs corpus, with diffs
```

## Deploy (Railway)

One service, one replica, sleeping disabled, health check `/health` (`railway.json`); the start command binds the
dynamic `PORT` (`railpack.json`). Deploys are made from the CLI (`railway up --service night-watch --ci`); the
service is not connected to GitHub, so pushes do not deploy.

## Tests

- Night 0 replay in its real wave order (exact decisions, reasons, facts) and replayed with duplicates
- Protocol: every error code, validation precedence, gaps, timeouts, duplicates, mismatches, stale seqs
- Ledger: balances, holds and capacity, freeze, verdicts
- Features: a Hypothesis differential oracle (random histories vs a brute-force reference), window boundaries
- Compiler: hand-written paraphrases for every keyword and operator, harder structures, and an independent
  160-rule corpus

## AI usage

Built with AI assistance, disclosed honestly:

- **ChatGPT** contributed the requirements analysis of the official documents and the overall technical strategy
  (stack choice, priorities across the scoring dimensions, deployment and submission plan). Its output was
  guidance only: it wrote no code in this repository.
- **Claude Code (Claude Opus)** wrote the service and tests under my direction, and ran builds, tests and deploys.
- **OpenAI Codex CLI** was used as an independent second opinion: it generated an English-rule test corpus from the
  official documents (reviewed before use — AI-written expectations are not ground truth). A read-only Codex audit
  of the release candidate reported nine reproducible defects (list parsing, typed event lists, feature
  matching, home-city facts, duplicate fingerprints, account ownership); each was checked against the
  specification, fixed by Claude Code, and kept as a regression test (`tests/test_codex_repro.py`).
- The running service uses **no AI at runtime**: the compiler is deterministic, rule-based code.
