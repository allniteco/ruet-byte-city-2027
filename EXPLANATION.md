# Explanation script (about 3 minutes)

**1. What it is (20 s).** Night Watch is a fraud decision service for one night of banking events. Every event
arrives at `POST /decide`; the service answers approve, hold or decline, with the reason, the facts it used and an
explanation. It runs as one Python process on Railway.

**2. Order before anything (35 s).** Events arrive out of order, duplicated and sometimes never. Each session keeps
a buffer: an event ahead of its turn waits; if the missing one does not arrive within the gap timeout, we move on
and a late copy is told `STALE_SEQ`. A duplicate in flight shares the same answer; a duplicate afterwards gets the
cached answer; the same seq with different content is `PAYLOAD_MISMATCH`. Because everything for a session runs on
one event loop in order, the ledger never races.

**3. English to rules (60 s).** The fraud desk writes rules in English. The compiler first takes out quoted text,
so a memo word can never be mistaken for grammar. It finds the outcome — decision, reason, freeze, stop — then
splits the condition on "both … and", "either … or", "all of these:", parentheses and "it is not the case that",
and reads each piece as fact, operator, value using the keyword table. If a rule mentions something the table does
not define, it becomes an unknown fact that behaves as missing — we never swap in a similar-sounding fact. If a
rule cannot be compiled, the whole update is rejected and the previous rules stay. Show: Night 0's three rules
compile exactly to the official AST; an independent 160-rule corpus from a second AI compiles exactly.

**4. Evaluation, features and ledger (35 s).** Rules run in priority order with strict types. History is indexed
per account, customer, card, device and payee, so a "last 30 minutes" feature is a binary search, not a scan.
Holds reserve money, verdicts release or capture it, hourly hold capacity and account freezes follow section 10.

**5. Proof (20 s).** Show the test run: Night 0 replayed in its real wave order, every error code, ledger cases, a
randomised oracle for features, the compiler corpus. Show the benchmark: waves of 30 concurrent requests with
duplicates, zero errors, every answer far under the 8-second limit.

**6. Honesty (10 s).** Built with Claude Code; Codex generated test rules and reviewed the code. No AI runs inside
the service.
