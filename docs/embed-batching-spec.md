# Embed Batching + Backgrounded Startup Sync

- **Issue:** #7 — startup auto-ingest dies the server when Ollama rejects an
  oversized embed call
- **Status:** in progress
- **Branch:** `dev/7-embed-batching`
- **Date:** 2026-12-09

## Objective

A startup auto-ingest over a corpus large enough that Ollama rejects the
single all-chunks embed call (HTTP 400) currently exits the process before
the MCP handshake: the server comes up dead with no diagnostic, and every
retry re-embeds from zero because no partial progress is stored.

This change makes the sync resilient:

1. Embed calls are **batched** (configurable size, default 64), so a
   rejection degrades to a failed batch instead of a dead server.
2. Each batch is **upserted as soon as it is embedded**, so a failed run
   resumes where it stopped — finished files are hash-skipped on the next
   pass.
3. The startup sync runs in a **background daemon thread**: the server
   answers the MCP handshake immediately, a failed startup sync is logged
   with the failing batch and the setting to tune, and the existing watcher
   tick (or a restart) retries it.

## Verified root cause (2026-12-09, read against the code)

- `embeddings.get_embeddings` issues **one** `ollama.embed` call for the
  whole input list (`src/rag_mcp/embeddings.py:22`).
- `ingest.sync_directory` stages **every** changed chunk, then makes **one**
  `get_embeddings` + **one** `store.upsert` for the entire corpus
  (`src/rag_mcp/ingest.py:233-241`) — request size grows with the corpus.
- `server.main()` runs the startup sync **synchronously**, unhandled,
  before `mcp.run()` (`src/rag_mcp/server.py:512-525`) — an unhandled
  `ResponseError` exits the process before the stdio handshake.

The triggering corpus (222 markdown files) is `working-data/claude-code-docs.tar.gz`
(untracked, copied into the worktree). The 400 threshold on the user's
Ollama setup was **never bisected** — no size claim appears anywhere in
comments, specs, or docs (D1).

## Superseded text

This spec supersedes, in the **archived** specs (which are not amended —
archival record, per project convention):

- `docs/archive/2026-11-02-watch-mode-spec.md` — the startup auto-ingest is
  described as running synchronously in `main()` before the watcher starts
  and before the server is handed to the client. From this change on, the
  startup sync runs in a daemon thread started before `mcp.run()`. The
  sleep-first first-tick rationale still stands: a successful startup sync
  is hash-skipped by the first tick, and a failed one is retried by it.
- `docs/archive/2026-11-18-sync-logging-spec.md` — lifecycle ordering is
  described as `project=` → `start:` → `startup sync:` → `mcp.run()` →
  `shutdown:`. From this change on, the `startup sync:` (or
  `startup sync skipped:` / `startup sync failed:`) line is emitted from
  the startup thread while `mcp.run()` is already serving; its position
  relative to `shutdown:` is not part of the contract (in production
  `mcp.run()` blocks, so the startup line precedes it).

## Locked decisions

| # | Decision |
|---|----------|
| D1 | Default batch size **64**. The observed-working size (128) was never bisected; no failure-threshold claim appears in code comments, specs, or docs. |
| D2 | Configurable via `[embeddings] batch_size` (TOML) and `RAG_MCP_EMBEDDINGS_BATCH_SIZE` (env). Precedence default < global `config.toml` < project `.rag-mcp.toml` < env, via the same `[embeddings]` merge as host/model. The **global** file works — the limit depends on the machine's Ollama. Validation reuses `config._parse_watch_interval` verbatim (bool/zero/negative/non-int all raise) with `source="embeddings.batch_size"` for **both** file and env values — the message names the config key, not the env var, exactly as `ingest.watch_interval` behaves. |
| D3 | The `start:` lifecycle line gains `embed_batch_size=<n>` (the effective value, always, even at the default), appended after `watch_interval`. |
| D4 | A batch rejection in any sync pass raises, from `ingest.sync_directory`, a `RuntimeError` with the pinned message: `embed batch <i>/<m> (<n> chunks) rejected by Ollama: <error>. Try lowering [embeddings] batch_size or RAG_MCP_EMBEDDINGS_BATCH_SIZE.` — `<i>`/`<m>` 1-based batch index/total, `<n>` the batch's chunk count, `<error>` the `ollama.ResponseError`'s `str()` (which includes `(status code: <code>)`). Only `ollama.ResponseError` is wrapped; other exceptions propagate unchanged. |
| D5 | Lifecycle line for a failed startup sync (emitted by the startup thread; the server keeps serving): `startup sync failed: <exception str>`. Composed with D4: `startup sync failed: embed batch 12/42 (64 chunks) rejected by Ollama: <error>. Try lowering [embeddings] batch_size or RAG_MCP_EMBEDDINGS_BATCH_SIZE.` The watcher's failure line (`watch sync failed: {exc!r}`) is untouched. |
| D6 | Each batch is embedded, then upserted, then the next batch starts (consecutive `batch_size` slices of the staged chunk lists; one `get_embeddings` + one `store.upsert` per batch). The **skip predicate became resume-safe** (pinned below) — a single-chunk hash check is not resume-safe, because a batch boundary can split one file's chunks: a file whose last batch never upserted would otherwise match on the first checked chunk's hash and be skipped with its tail missing forever (the all-chunks form and why it is needed are pinned below; see amendment ledger #3). A failed pass raises before `store.delete_ids` runs (deletions recompute on the next pass), as today. |
| D7 | The startup sync runs in a **daemon thread** started after the `start:` line and before `mcp.run()`; it reuses `_make_sync_fn` (same `try_write_lock` + `sync_directory` contract as a watcher tick). Lock held → existing `startup sync skipped: write lock held` line; success → existing `startup sync: <counts>` line; failure → D5 line. `mcp.run()` is never blocked and never aborted by a startup sync error. The recovery path for a failed startup sync is the first watcher tick (or a restart). |
| D8 | The optional half-size retry is **not implemented**. "Log that the fallback ran" needs a logging channel the embeddings/sync seam does not have (lifecycle logging is `_LogSink`'s), and D5's message already names the setting to tune. If it is ever wanted, it is a new spec. |
| D9 | Out of scope: `add_documents` batching (a manual call with more than 64 documents still sends one embed request) and `query_documents` (single text; no batch concern). |
| D10 | **SIGTERM hard exit.** The SIGTERM handler keeps raising `SystemExit(128+SIGTERM)` (pinned handler contract) and additionally records `signum` in the shutdown-state dict. But a `SystemExit` unwinding out of a **live** `mcp.run()` can skip the SDK's anyio threadpool teardown: a non-daemon worker thread stays blocked on the stdin read, and the interpreter shutdown joins it forever (racy — e2e probes hung 3/3, isolated test runs 4/5, while pre-fix main exits in 0.0 s). So `main()`'s `finally`, after emitting the `shutdown:` line and closing the sink, exits via `os._exit(128+SIGTERM)` only when **both**: the real handler ran (`shutdown_state["signum"]` present — the simulated in-process case never sets it) **and** a `SystemExit` with code `128+SIGTERM` is in flight (`sys.exception()`). The conjunction is what keeps the locked in-process test `test_server.py::test_main_shutdown_line_emitted_when_run_raises` green: it simulates a `SystemExit(143)` out of a mocked `mcp.run()` with the handler install patched, and its contract is that the `SystemExit` propagates with the `shutdown: reason=exit` line. The shutdown line is emitted first (per-line flush); normal exits proceed through regular interpreter shutdown. A SIGTERM landing mid-upsert kills the write in flight; that is safe because a ChromaDB batch upsert is one SQLite transaction (it commits or rolls back), the OS releases the write lock on exit, and the D6 resume predicate re-indexes whatever the interrupted pass left partial. |

**D6 skip predicate (pinned).** In `sync_directory`, per file:

```python
new_chunks = chunk_text(stripped_text)          # computed before the skip check
needs_reindex = (
    not prior_chunks
    or any(c["content_hash"] != digest for c in prior_chunks)
    or len(prior_chunks) != len(new_chunks)
)
```

plus the existing frontmatter-migration OR, unchanged. The predicate
compares **every** stored chunk's hash, not one chunk's: a single-chunk
check is fooled by a partially re-indexed *changed* file whose old and new
versions have the same chunk count — a pass killed after its early batches
upserted leaves the early chunks at the new digest and the tail at the old,
and both the hash (via the first checked chunk) and the count match, so the
file would be skipped with a stale tail forever. The all-chunks form is also
order-independent: `get_all_metadata()`'s return order is unspecified, and
the pre-amendment pin implicitly assumed chunk 0 comes first. Every existing
test corpus is fully synced — every chunk of a file carries that file's
digest, and stored count equals computed count — so the predicate is
behavior-identical for them. (Amendment ledger #3 supersedes the
pre-amendment pin of `prior_hash != digest` from `prior_chunks[0]` or a
count mismatch.)

## Pinned names, signatures, formats

**config.py**
- `DEFAULT_EMBED_BATCH_SIZE = 64` (module constant beside the other `DEFAULT_EMBEDDINGS_*` constants)
- `Config.embeddings_batch_size: int = 64` (new frozen field, first in the default group, after `project_root`)
- Wiring in `load_config()` mirrors the `watch_interval` pattern: env `RAG_MCP_EMBEDDINGS_BATCH_SIZE` first, else `embeddings["batch_size"]` from the merged `[embeddings]` dict, else `DEFAULT_EMBED_BATCH_SIZE`; both file and env values pass through `_parse_watch_interval(raw, "embeddings.batch_size")`.

**ingest.py**
- `sync_directory(..., batch_size: int = 64)` — new keyword-only optional parameter appended after `patterns`. Optional (not required) so every existing caller and test call site stays source-compatible; the value 64 mirrors `DEFAULT_EMBED_BATCH_SIZE` by D1 — intentional library-level duplication, not a second user-facing source of truth.
- `import ollama` (exception type only).
- Embed/upsert loop over consecutive `batch_size` slices: on `ollama.ResponseError`, `raise RuntimeError(<D4 message>) from err`; `store.delete_ids(collection, ids_to_delete)` stays after the loop.
- Docstring updated: batching, per-batch upsert, count-aware resume.

**server.py**
- `start:` line format: `start: persist_dir='<d>' ingest_dir='<d>' collection='<c>' watch=<b> watch_interval=<i> embed_batch_size=<n>`
- `_make_sync_fn`: the `sync_directory` call gains `batch_size=config.embeddings_batch_size`.
- `sync` tool: the `sync_directory` call gains `batch_size=config.embeddings_batch_size`.
- New `_run_startup_sync(sync_fn, sink) -> None` — the daemon thread target: `result = sync_fn()` in try/except; exception → `_emit(sink, f"startup sync failed: {exc}")`; `_SKIP_TICK` → `_emit(sink, "startup sync skipped: write lock held")`; dict → `_emit(sink, f"startup sync: {_format_sync_counts(result)}")`.
- `main()`: when `config.ingest_dir` is set, `threading.Thread(target=_run_startup_sync, args=(_make_sync_fn(store, config), sink), daemon=True)` starts **before** `mcp.run()`; the synchronous startup block is removed. Watcher start is unchanged (still gated on `config.ingest_watch`, still started after the startup thread is started).

**_config_cli.py**
- `GLOBAL_TEMPLATE` gains under `[embeddings]`, after `model`, exactly:
  ```toml
  # Optional: max chunks per Ollama embed call. Lower it if your Ollama
  # setup rejects large batches.
  # batch_size = 64
  ```
  Commented out. The project template has no `[embeddings]` section and is unchanged.

## Test plan

House style: explicit `environ` mappings, module-level mock patches, real
`VectorStore` against `tmp_path`, flat functions, descriptive docstrings.
`ollama.ResponseError` constructs trivially — `ollama.ResponseError("body", 400)`;
`str()` renders `body (status code: 400)`.

**Chunk 1 — config** (`tests/test_config.py`, additive):
- `test_load_config_embeddings_batch_size_default` — unset → 64.
- `test_project_embeddings_batch_size_parsed` — project `[embeddings] batch_size = 32` → 32.
- `test_global_embeddings_batch_size_parsed` — global-file value is used.
- `test_project_batch_size_overrides_global_and_env_overrides_all` — full precedence chain.
- `test_env_batch_size_invalid_values_raise` — env `"0"`, `"-3"`, `"abc"` → `ValueError` matching `embeddings.batch_size`.
- `test_project_batch_size_invalid_values_raise` — TOML `0`, `-3`, `"ten"`, `2.5`, `true` → `ValueError` matching `embeddings.batch_size`.

**Chunk 2 — ingest batching** (`tests/test_ingest.py`, additive):
- `test_sync_batches_embeddings_by_batch_size` — 5 chunks, `batch_size=2` → 3 `get_embeddings` calls of 2/2/1 docs in order, one upsert per batch, counts correct.
- `test_sync_small_corpus_single_embed_call` — ≤64 chunks at default → one embed call (no small-corpus regression).
- `test_sync_embed_batch_failure_raises_with_pinned_message` — mocked embed raises `ResponseError("too many tokens", 400)` on the 2nd batch → `RuntimeError` matching the D4 format (batch `2/3`, chunk count, both setting names, `(status code: 400)`).
- `test_sync_failed_batch_keeps_earlier_batches` — batch 2 of 3 fails → the store holds only batch-1 chunks; deletions did not run.
- `test_sync_partial_upsert_resume` — a 3-chunk file at `batch_size=2`: batch 2 (the file's tail chunk) fails; a second run (embeds now succeed) re-indexes the partial file fully and converges; a third run is a no-op (no embed calls, `unchanged=1`). Pins the D6 count-aware predicate.
- `test_sync_changed_file_partial_upsert_resumes` — a changed file whose old and new versions have the same chunk count; the kill state is simulated by upserting only the file's early chunks with the new digest; the next pass must re-index (not skip) and every stored chunk must carry the new digest. Pins the D6 all-chunks predicate (amendment #3).

**Chunk 3 — server wiring** (`tests/test_server.py`, `tests/test_ingest_watch.py`):
- Sanctioned amendment: `test_make_sync_fn_passes_ingest_args` — the stub config gains `embeddings_batch_size=64` and the expected call gains `batch_size=64`.
- `test_server.py::test_sync_tool_forwards_batch_size` (new) — the `sync` tool passes `batch_size` from config.
- Sanctioned amendment (start-line portion): `test_main_logs_start_startup_and_shutdown` — the stub config gains `embeddings_batch_size=64` and `texts[1]` is the D3 format.

**Chunk 4 — backgrounded startup sync** (`tests/test_server.py`; all sanctioned main() rewrites):
- `test_main_auto_ingest_forwards_host_model` → rewrite: `main()` starts the startup-sync daemon thread (patched `threading.Thread`, first call, `target=_run_startup_sync`); invoking the captured target with the captured args calls `sync_directory` once with `embeddings_host`/`embeddings_model` **and** `batch_size`.
- `test_main_starts_watcher_thread` → rewrite: two threads — startup sync first, watcher second — both daemon.
- `test_main_watch_disabled_starts_no_thread` → rewrite: exactly one thread (startup sync only) when watch is off.
- `test_main_without_ingest_dir_starts_no_thread` → unchanged (no threads at all).
- `test_main_startup_lock_held_skips_sync` → rewrite: invoking the captured target → `startup sync skipped: write lock held`, `sync_directory` never called.
- `test_main_startup_lock_free_syncs_and_releases` → rewrite: invoking the captured target → `startup sync: <counts>` line, lock released (probe).
- `test_main_startup_sync_failure_logs_and_keeps_serving` (new) — the sync callable raises → invoking the target logs `startup sync failed: <msg>`, no exception escapes, `mcp.run()` still called.
- `test_main_logs_start_startup_and_shutdown` → chunk-4 portion: the captured startup target is invoked after `main()`; the line set (`project=`, `start:`, `startup sync:`, `shutdown:`) is pinned by membership — content, not order, between the thread line and `shutdown:` (order is nondeterministic under a mocked `mcp.run()`; in production `mcp.run()` blocks, so the startup line precedes it).

**Chunk 5 — init template** (`tests/test_config_cli.py`, sanctioned):
- The file's `GLOBAL_TEMPLATE` constant gains the pinned three lines; the existing exact-match tests then enforce the new template.

**Chunk 6 — user-facing docs (no tests):**
`README.md` (config section, global config example, env var table),
`docs/configuration-spec.md`, `CHANGELOG.md` `[Unreleased]`, `AGENTS.md`
(env var list, config description, and the unattended-workflow note that
worktrees are created via OpenCode's built-in worktree tooling — the session
sandbox cannot write sibling directories; this run's worktree lives at
`~/.local/share/opencode/worktree/56b801/rag-mcp-7-embed-batching`).

**Chunk 7 — live e2e (verification record for the handoff, not tests):**
real corpus + real Ollama, scratch project dir, scratch persist dir,
lifecycle logging on:
1. Baseline (main-checkout code, pre-fix): expect the 400 death; record whether it reproduces — no threshold claim either way.
2. Patched: MCP handshake completes while the startup sync runs; `startup sync:` success line; `query_documents` returns ranked, source-attributed results.
3. Resume: SIGTERM the server mid-sync, restart → the count-aware skip converges it; no finished file is re-embedded.
4. No-op restart: clean restart → all `unchanged`.

**Chunk 7a — SIGTERM hard exit (spec amendment; discovered during chunk 7)**
(`tests/test_server.py`, additive; subprocess pattern per
`test_lock_integration.py`):
- `test_main_sigterm_exits_without_hanging` — spawns a real `rag_mcp.server`
  subprocess (tmp project, empty corpus, `watch = false`, logging on,
  `RAG_MCP_*` env isolated with a minimal global config via
  `RAG_MCP_CONFIG`), waits for the `start:` line, sends SIGTERM; asserts the
  process exits within 15 s with code `128+SIGTERM` and the log contains
  `shutdown: reason=SIGTERM`. RED: the unpatched child hangs after the
  shutdown line and the test fails on its timeout assertion.

## Sanctioned amendments to committed tests (user-approved 2026-12-09)

- `test_server.py::test_main_logs_start_startup_and_shutdown` — start-line format (chunk 3); startup-line threading and order (chunk 4).
- `test_server.py::test_main_auto_ingest_forwards_host_model` — sync becomes threaded (chunk 4).
- `test_server.py::test_main_starts_watcher_thread` / `test_main_watch_disabled_starts_no_thread` — thread counts (chunk 4).
- `test_server.py::test_main_startup_lock_held_skips_sync` / `test_main_startup_lock_free_syncs_and_releases` — sync becomes threaded (chunk 4).
- `test_ingest_watch.py::test_make_sync_fn_passes_ingest_args` — `_make_sync_fn` forwards `batch_size` (chunk 3).
- `test_config_cli.py::GLOBAL_TEMPLATE` constant — template content (chunk 5).

All other committed tests are untouched; in particular every existing
`test_ingest*.py` call site and assertion stays source-compatible because
`batch_size` is an optional keyword defaulting to 64.

## Process

1. This spec commits first (commit subagent).
2. Chunks 1–5 in order. Per chunk: RED — tests first via the test subagent
   (`./scripts/run-tests.sh -q`), failures must be assertion failures from
   missing behavior → commit tests → implement (smallest correct change) →
   verify (full suite + `pre-commit run --all-files`) → commit
   implementation (commit subagent).
3. Chunk 6 docs pass, then chunk 7 e2e, then the handoff report
   (branch, worktree path, commit list, final test/pre-commit results,
   e2e record, finish steps).

## Amendment ledger

| # | Date | Amendment |
|---|------|-----------|
| 1 | 2026-12-09 | D10 added: `main()` hard-exits via `os._exit(128+SIGTERM)` when a `SystemExit(128+SIGTERM)` is in flight, after the shutdown line — a `SystemExit` unwinding out of a live `mcp.run()` leaves an anyio worker thread the interpreter shutdown joins forever (e2e SIGTERM probe: pre-fix exits in 0.0 s, branch hung 60+ s). New test `test_server.py::test_main_sigterm_exits_without_hanging` (subprocess). No locked test contract is amended: the handler still raises `SystemExit(128+SIGTERM)`, and in-process tests mock `mcp.run()` so no `SystemExit` is in flight and the hard exit is never reached. |
| 2 | 2026-12-09 | D10 refined: the hard exit is gated on the real handler having run — the handler now also records `state["signum"]`, and the `finally` requires that key **and** the in-flight `SystemExit(128+SIGTERM)`. The first implementation (in-flight `SystemExit` alone) killed the pytest process at the locked test `test_main_shutdown_line_emitted_when_run_raises`, which simulates a `SystemExit(143)` out of a mocked `mcp.run()` with the handler install patched; that test's contract (exception propagates, `shutdown: reason=exit` emitted) is unchanged and stays green. |
| 3 | 2026-12-10 | D6 refined (pre-merge review feedback): the skip predicate now requires **every** stored chunk for a source to carry the current digest, not just the first checked chunk's hash. The chunk-0 form left a stale-tail hole for a *changed* file whose old and new versions have the same chunk count: a pass killed after its early batches upserted left chunk 0 at the new digest and the tail at the old, and both the hash (via chunk 0) and the count matched, so the next pass skipped the file with the tail stale forever. The all-chunks form also removes the implicit ordering assumption on `get_all_metadata()` (unspecified return order; the chunk-0 check assumed chunk 0 comes first). New test `test_ingest.py::test_sync_changed_file_partial_upsert_resumes` (same-count edit, kill state simulated, second pass must re-index and converge). Every existing test corpus is fully synced — one digest per file across all chunks — so no existing test changes behavior. D10 also records that a SIGTERM mid-upsert is safe (batch upsert is one SQLite transaction; the OS releases the lock; the D6 resume predicate re-indexes the partial file). |
