# Repository Guidelines

## Project Overview

MCP server exposing RAG (Retrieval-Augmented Generation) tools for ingesting document chunks and retrieving relevant context. Embeddings generated via local Ollama instance, vectors persisted in ChromaDB. Communicates over stdio transport using the Model Context Protocol.

## Architecture & Data Flow

```
Client (MCP) → server.py (MCPServer) → get_embeddings() → Ollama API
                                    → VectorStore → ChromaDB
```

**Module responsibilities:**
- `config.py`: `Config` frozen dataclass plus `load_config()`/`get_config()`. Loads a global `config.toml` (only `[embeddings]`) and a project `.rag-mcp.toml` (discovered by cwd walk-up) with `RAG_MCP_*` env overrides. Resolves relative paths in the project file against the project root and constrains them to it; `project_root` is exposed on the config so the log tag and path rendering never re-derive it. Validates eagerly (fail fast), including strict bool/int validation for `[embeddings] batch_size`, `[ingest] watch`/`watch_interval`, and the project-local `[logging] path`/`enabled` (`enabled` defaults to `false` — logging is opt-in; `[logging]` is rejected in the global file).
- `server.py`: MCPServer entry point, defines 5 tools (add_documents, query_documents, list_collections, delete_collection, sync) plus `--help`/`readme` CLI commands; module-level `mcp` plus a lazy `store` built in `main()` and accessed via `get_store()`. `main()` runs the startup auto-ingest in a background daemon thread and starts the background ingest watcher after it (see `docs/embed-batching-spec.md` for the pinned contract) and emits the lifecycle lines (`project=`, `start:`, `startup sync:`, `startup sync failed:`, `watch sync:`, `shutdown:`) through `_LogSink`, a dual stderr + project-file sink that stays silent unless `logging_enabled` is true (see `docs/archive/2026-11-18-sync-logging-spec.md`)
- `embeddings.py`: Ollama embedding client, `get_embeddings(texts, host, model)` with compatibility shim for SDK >=0.4 (host/model passed in, no `os.environ` access)
- `store.py`: ChromaDB wrapper class `VectorStore` with add/query/upsert/get_all_metadata/delete_ids/list_collections/delete_collection operations
- `lock.py`: cross-process write lock guarding the persist dir — `try_write_lock`/`write_lock` context managers (filelock try-acquire, never blocks) around the five write call sites in `server.py`; `WriteLockHeldError` for manual-tool contention; `_UNLOCKED` pass-through before `main()` records the dir (see `docs/archive/2026-11-22-write-lock-spec.md`)
- `ingest.py`: directory-to-vector-store sync (`should_include`, `iter_markdown_files`, `chunk_text`, `file_hash`, `sync_directory` with `patterns` filtering, `parse_frontmatter`, `strip_frontmatter`). Parses YAML frontmatter from markdown files and stores metadata (title, url, tags, created, updated). Reserved sync keys (`source`, `content_hash`, `chunk_index`) are set after the frontmatter spread so same-named frontmatter fields (e.g. Obsidian `source:` URLs) can never displace them. Contentless files (empty after frontmatter strip) store nothing and count as `unchanged`, so the sync converges. `should_include` is the pure `fnmatch` matcher (ordered patterns, last-match-wins, `!` negates, case-insensitive). The one module that composes the other two — takes a `VectorStore` instance plus `embeddings_host`/`embeddings_model` as parameters (never globals) so it stays unit-testable
- `_config_cli.py`: CLI for `rag-mcp-config init` utility, writes starter global and project config files
- `__about__.py`: Package version single source of truth (`__version__`)
- `__init__.py`: Package marker, re-exports `__version__` from `__about__.py`

**Data flow:**
1. `main()` loads config via `get_config()` (fail fast) and builds the `VectorStore` from `chroma_persist_dir`
2. Client calls `add_documents` or `query_documents` via MCP stdio
3. Tool handler fetches `embeddings_host`/`embeddings_model` from `get_config()` and calls `get_embeddings()`
4. `get_embeddings()` calls Ollama API with the given host/model
5. For add: embeddings + documents stored in ChromaDB via `VectorStore.add()`
6. For query: embeddings used to search ChromaDB via `VectorStore.query()`, results formatted and returned

**Incremental sync design** (`ingest.sync_directory`): every chunk's metadata carries `source` (relative path), `content_hash` (sha256 of the whole file, identical across all chunks of that file), and `chunk_index`. Chunk IDs are deterministic (`source::chunk_index`), which makes `VectorStore.upsert` idempotent instead of duplicating rows on re-sync. Re-syncing an unchanged file costs zero Ollama calls — the hash comparison short-circuits before chunking/embedding. The skip is chunk-count-aware (`prior_hash != digest` OR stored/computed counts differ) so a file whose last batch never upserted (a batch boundary can split one file's chunks) is re-indexed instead of skipped with its tail missing. Changed chunks are embedded and upserted in consecutive `batch_size` slices (default 64) — one embed + one upsert per batch — so a rejected batch raises a `RuntimeError` naming the batch and the setting to tune, earlier batches persist, and the next pass resumes. A file with fewer chunks than before has its orphaned trailing chunk IDs explicitly deleted (upsert alone can't shrink a document's chunk count). Files removed from disk are detected by diffing the sync pass's seen `source` set against everything already in the collection. Both the `sync` tool handler (no-arg, reads corpus from config) and the startup auto-ingest pull `embeddings_host`/`embeddings_model` plus `patterns` and `batch_size` (ordered `fnmatch` via `should_include`, applied before `seen_sources` so excluded files never hit Ollama and deletions work via the existing diff; zero-match patterns warn on stderr) from `get_config()` and pass them through to `ingest.sync_directory`.

No dependency injection framework — direct instantiation with TOML + env configuration loaded by `config.py`.

## Key Directories

```
src/rag_mcp/          # Source modules (src-layout)
  config.py           # TOML + env configuration, validation
  server.py           # MCPServer server and tool definitions
  lock.py             # cross-process write lock for the persist dir
  embeddings.py       # Ollama embedding client
  store.py            # ChromaDB vector store wrapper
  ingest.py           # Markdown directory sync
  _cli.py             # Shared CLI helpers (bare --version flag for all entry points)
  _config_cli.py      # CLI for rag-mcp-config init utility
  __about__.py        # Package version single source of truth
  __init__.py         # Package marker (re-exports __version__ from __about__.py)
tests/                # Test suite (flat structure, no classes)
  test_config.py      # 31 tests for configuration loading (global + project + env + ingest patterns)
  test_config_cli.py  # 8 tests for rag-mcp-config init utility
  test_server.py      # 29 tests for MCP tools (including sync patterns wiring)
  test_embeddings.py  # 2 tests for embedding client
  test_store.py       # 5 tests for vector store
  test_ingest.py      # 6 tests for directory sync
  test_frontmatter.py # 7 tests for YAML frontmatter parsing
  test_ingest_frontmatter.py # 12 tests for frontmatter metadata storage and migration
  test_query_structured.py # 8 tests for structured query responses
  test_ingest_patterns.py # 15 tests for ordered patterns filtering (should_include + sync integration)
  test_version.py     # 1 test for package version (allows .dev local versions)
scripts/
  issue-branch      # repo-mgmt-scripts lifecycle core (symlink into the submodule)
  deletebranch      # repo-mgmt-scripts: delete branch local+origin
  release / tag     # repo-mgmt-scripts utility entry points
  functions.sh      # repo-mgmt-scripts shared helpers (symlink)
  read_about_version.py / write_about_version.py  # version file tooling (symlinks)
  project_settings.sh  # per-project suite configuration
  run-tests.sh      # test gate (referenced by project_settings.sh)
  git-rename-tag.sh # tag utility
submodules/
  repo-mgmt-scripts/  # the shared workflow suite (git submodule)
docs/                 # Current specs
docs/archive/         # Completed/superseded specs, named YYYY-MM-DD-<topic>-spec.md
.rag-mcp.toml         # Optional project-local config (chromadb + ingest, version-controllable)
```

## Development Commands

Agents run from the project root — invoke scripts in plain form
(e.g. `./scripts/run-tests.sh -q`), never as `cd <path> && …` compound
wrappers, which cannot be pre-approved and prompt every time.

```bash
# Setup
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

# Run tests (project-local .venv if present, else ~/.virtualenvs/rag-mcp; never run pytest directly)
./scripts/run-tests.sh [pytest args]       # e.g. ./scripts/run-tests.sh -q
# Lint/format (pre-commit hooks: flake8, autopep8, isort, pyupgrade, shellcheck)
pre-commit run --all-files

# Run server manually
rag-mcp                          # via installed entry point
python -m rag_mcp.server         # via module

# Production install (isolated)
pipx install .
```

## Code Conventions & Common Patterns

**Type hints:** Full type annotations on all function signatures. Use `list[str]` not `List[str]` (Python 3.10+). Return types explicit.

**Configuration:** Loaded by `config.py` from a global `config.toml` (only `[embeddings]`) and a project `.rag-mcp.toml` (discovered by cwd walk-up) with `RAG_MCP_*` env overrides. Precedence: defaults < global file < project file < env vars.

Environment variables (all optional overrides):
- `RAG_MCP_CONFIG` — explicit global config file path (default: `platformdirs.user_config_dir("rag-mcp")/config.toml`)
- `RAG_MCP_EMBEDDINGS_HOST` (default: `http://localhost:11434`) — Embedding provider API endpoint
- `RAG_MCP_EMBEDDINGS_MODEL` (default: `nomic-embed-text`) — Embedding model name
- `RAG_MCP_EMBEDDINGS_BATCH_SIZE` (default: `64`) — Max chunks per Ollama embed call; positive integer
- `RAG_MCP_CHROMA_PERSIST_DIR` (required) — ChromaDB persistence directory; must be set in `.rag-mcp.toml` or this env var
- `RAG_MCP_INGEST_DIR` (unset by default) — directory auto-ingested at startup via `sync_directory`
- `RAG_MCP_INGEST_COLLECTION` (default: `default`) — collection for the startup auto-ingest
- `RAG_MCP_INGEST_WATCH` (default: `true`) — enable/disable the background re-sync watcher (`true`/`false` only; anything else raises `ValueError`)
- `RAG_MCP_INGEST_WATCH_INTERVAL` (default: `30`) — seconds between background re-syncs; positive integer
- `RAG_MCP_LOGGING_PATH` (default: `<project root>/.rag-mcp.log`) — project-local log file; relative resolves inside the project root
- `RAG_MCP_LOGGING_ENABLED` (default: `false`) — lifecycle logging is opt-in; `true`/`false` only, anything else raises `ValueError`

Global TOML keys: `[embeddings] host`/`model`/`batch_size`. Project TOML keys: `[embeddings]` (optional override, incl. `batch_size`), `[chroma] persist_dir`, `[ingest] directory`/`collection`/`watch`/`watch_interval`/`patterns`, `[logging] path`/`enabled` (watch, watch_interval, patterns, logging are project-local only; `[logging]` in the global file raises, unlike the ignored `[chroma]`/`[ingest]`). Relative paths in the project file resolve against the project root and must stay within it.

**Error handling:**
- Validation errors raise `ValueError` with descriptive messages (e.g., mismatched list lengths)
- Ollama SDK compatibility: `try/except TypeError` fallback for `host` kwarg removal in SDK >=0.4
- Empty inputs handled with early returns (e.g., `get_embeddings([])` returns `[]`)

**Module-level state:**
- `server.py` creates a module-level `mcp = MCPServer("rag-mcp")`; `store` is a `None` placeholder built in `main()` and accessed via `get_store()` (raises `RuntimeError` if unset)
- `config.py` caches a `Config` singleton via `get_config()` (loaded once, fail fast)
- Tools are decorated with `@mcp.tool()` and reference `get_store()`/`get_config()`
- Auto-ingest (`ingest.directory`/`RAG_MCP_INGEST_DIR`) runs inside `main()`, not at module level — module-level execution would fire on every `import rag_mcp.server`, including test imports, silently hitting the filesystem and Ollama during `pytest`

**Testing patterns:**
- Mock external dependencies at module level: `patch("rag_mcp.embeddings.ollama.embed")`, `patch("rag_mcp.server.get_store")`, `patch("rag_mcp.server.get_config")`, `patch("rag_mcp.server.get_embeddings")`
- Use `tmp_path` fixture for ChromaDB filesystem isolation in store and ingest tests
- Fixtures inline in test modules; `tests/conftest.py` holds the autouse
  VectorStore-cleanup fixture (unclosed chromadb clients leak ~6 fds each;
  the suite's peak must stay under macOS's stock 256-fd default)
- Flat test structure (functions, not classes)
- Descriptive docstrings explain test intent
- `pytest.raises(ValueError)` for validation errors
- `MagicMock()` for response objects with specific attributes (e.g., `mock_response.embeddings`)
- `test_store.py`/`test_ingest.py` use a real `VectorStore` against `tmp_path` (no Chroma mocking); `test_config.py` passes an explicit `environ` mapping; `test_server.py`/`test_embeddings.py` mock module-level dependencies

**Naming:**
- snake_case for functions and variables
- PascalCase for classes (`VectorStore`)
- Test names: `test_<module>_<behavior>` (e.g., `test_get_embeddings_empty_input`)

## Important Files

**Entry points:**
- `src/rag_mcp/server.py:main()` — CLI entry point, calls `mcp.run()` for stdio transport
- `src/rag_mcp/_config_cli.py:main()` — CLI entry point for `rag-mcp-config init`
- Console scripts: `rag-mcp` → `rag_mcp.server:main` (`--help`/`readme` and MCP server), `rag-mcp-config` → `rag_mcp._config_cli:main` (defined in `pyproject.toml`)

**Configuration:**
- `pyproject.toml` — Single source of truth for package metadata, dependencies, build system, entry points, pytest config
- `.gitignore` — Excludes .venv, __pycache__, build artifacts, chroma_data/, .pytest_cache/, uv.lock
- `.pre-commit-config.yaml` — Lint/format hooks (flake8, autopep8, isort, pyupgrade, shellcheck)

**Key modules:**
- `src/rag_mcp/config.py` — `Config` dataclass, `load_config()`/`get_config()` with global+project TOML + env validation; resolves relative paths against project root; exposes `project_root` and `logging_path`
- `src/rag_mcp/server.py` — MCPServer server, 5 tool definitions, `get_store()`/`get_config()` wiring, `_LogSink` dual-sink lifecycle logging (`docs/archive/2026-11-18-sync-logging-spec.md`)
- `src/rag_mcp/lock.py` — cross-process write lock (`try_write_lock`/`write_lock`, `WriteLockHeldError`) serializing writes on one persist dir (`docs/archive/2026-11-22-write-lock-spec.md`)
- `src/rag_mcp/embeddings.py` — `get_embeddings(texts, host, model)` with Ollama SDK compatibility shim
- `src/rag_mcp/store.py` — `VectorStore` class wrapping `chromadb.PersistentClient`
- `src/rag_mcp/ingest.py` — `sync_directory()` with `patterns` filtering via `should_include`, batched embed/upsert (default 64), deterministic chunk IDs and count-aware incremental re-sync
- `src/rag_mcp/_cli.py` — `add_version_argument()` shared argparse helper; bare `--version` on every CLI, exits before config load

## Runtime/Tooling Preferences

**Python version:** >=3.12 (uses `list[str]` syntax and stdlib `tomllib`)

**Build system:** setuptools with src-layout. Standard PEP 517/518 packaging.

**Dependencies:**
- Runtime: `mcp`, `ollama`, `chromadb`, `platformdirs`, `pyyaml`
- Dev: `pytest`

**Package managers:** Works with `pip`, `pipx`. `uv.lock` exists but is gitignored; on macOS the configured index may lack `onnxruntime` wheels (a transitive `chromadb` dependency) — if `uv sync` fails to resolve, fall back to `venv` + `pip install -e ".[dev]"` rather than fighting the lockfile.

**Prerequisites:**
- Ollama running locally
- Embedding model pulled: `ollama pull nomic-embed-text`

## Testing & QA

**Framework:** pytest

**Test count:** 220 tests total
- `test_config.py`: 64 tests (defaults, global+project+env precedence, cwd walk-up discovery, relative-path resolution, subpath constraint, `~` expansion, missing/invalid config files, invalid host/model, missing ingest dir, `get_config()` caching, ingest patterns, ingest watch/watch_interval validation, `[embeddings] batch_size` default/parse/precedence and strict validation, `project_root`, `[logging] path` resolution/validation and global-file rejection, `[logging] enabled` default-off plus file/env opt-in and strictness)
- `test_config_cli.py`: 9 tests for `rag-mcp-config init` utility (writes both files, skips existing, mkdir parents, cwd-only project, help/unknown verb)
- `test_embeddings.py`: 2 tests (empty input, success passes host/model)
- `test_frontmatter.py`: 7 tests (YAML frontmatter parsing, stripping, invalid YAML handling)
- `test_ingest_frontmatter.py`: 12 tests (frontmatter metadata storage, migration, incremental sync with frontmatter)
- `test_store.py`: 7 tests (add+query, ID generation, validation, lifecycle, empty collection, close() releases file descriptors, close() idempotency)
- `test_server.py`: 58 tests (add_documents, query_documents happy+empty, list_collections, delete_collection, empty documents, validation, main config error guidance, main auto-ingest forwards host/model, main watcher start gating, main --help/readme/unknown-command behavior, server metadata, rag://readme resource, tool descriptions, sync patterns wiring, sync tool + `_make_sync_fn` forward `batch_size`, `start:` line `embed_batch_size=`, backgrounded startup-sync thread + `startup sync failed:` containment, SIGTERM subprocess no-hang, `_instance_tag`, `_display_path`, sink stderr/file forms with `pid=`, rotation, warn-once degrade, disabled-sink no-op, `project=`/start/startup/shutdown lines, write-lock held/free/None pairs for add/sync/delete/startup)
- `test_query_structured.py`: 8 tests (structured response format, compact mode, source deduplication, distance rounding, ranking)
- `test_ingest.py`: 14 tests (chunking short/long text, first-time sync, noop re-sync, changed-file re-sync, deleted-file re-sync, per-batch embed calls, pinned batch-failure message with earlier batches persisting, count-aware partial-upsert resume, changed-file same-count partial re-index resume)
- `test_ingest_patterns.py`: 15 tests for ordered patterns filtering (should_include + sync integration)
- `test_ingest_watch.py`: 14 tests (watch loop sleep-first tick order, prompt-exit cancel semantics, failed-tick error-continue, `_make_sync_fn` argument contract, daemon `_start_watcher`, sink forwarding, gated tick line, server-import safety, lock-held tick skip via `_SKIP_TICK`, skip-then-recover loop)
- `test_lock.py`: 7 tests (canonical lock path incl. relative spelling, try/write acquire + release, held contention yielding None, abrupt-exit release, pinned `WriteLockHeldError` wording, `None` pass-through yielding `_UNLOCKED`)
- `test_lock_integration.py`: 2 tests (two subprocesses on one persist dir — one winner, one clean skip; killed holder releases via the kernel)
- `test_version.py`: 1 test for package version (allows .dev local versions)

**Test isolation:**
- External dependencies mocked at module level
- ChromaDB uses `tmp_path` for filesystem isolation (no shared state between tests)
- No test interdependencies

**Running tests:** always through the script, never `pytest` directly:
```bash
./scripts/run-tests.sh                       # all tests
./scripts/run-tests.sh -v                    # verbose output
./scripts/run-tests.sh tests/test_server.py  # specific module
```
`run-tests.sh` prefers a project-local `.venv` in the checkout over the
shared `~/.virtualenvs/rag-mcp`, so a feature worktree's own venv is what
tests its code (see Unattended Workflow below).
Agents delegate test runs to the test subagent, passing the command in plain form.

**Coverage expectations:** Tests enforce contracts around:
- Input validation (mismatched list lengths raise `ValueError`)
- Empty input handling (early returns, no external calls)
- Default behavior vs environment variable overrides
- Auto-generated IDs (UUID strings, unique)
- Collection lifecycle (create, list, delete)
- Query results (structured response format, ranking, metadata, distances)
- Incremental sync (idempotent re-sync, changed/deleted file detection)
- YAML frontmatter parsing (extraction, stripping, invalid YAML handling)
- Frontmatter metadata storage and migration

**Mocking strategy:**
- Embeddings: `patch("rag_mcp.embeddings.ollama.embed")` returns `MagicMock` with `.embeddings` attribute
- Server: `patch("rag_mcp.server.get_store")`, `patch("rag_mcp.server.get_embeddings")`, and `patch("rag_mcp.server.get_config")` mock module-level dependencies
- Config: `load_config()` accepts an explicit `environ` mapping; `test_config.py` passes one instead of mutating `os.environ`
- Store/Ingest: Uses real ChromaDB with `tmp_path`, no mocking

**Test contracts are locked:** Tests were committed before implementation (TDD). Do not modify tests to fix implementation bugs — fix the implementation instead.

## Enforced Workflow

- **Plan approval:** Code changes begin only after the user reviews/approves the plan. Developing a plan is not approval.
- **Plan artifacts live in `docs/`:** the agreed design is written to `docs/<topic>-spec.md` (undated; superseded specs move to `docs/archive/` as `YYYY-MM-DD-<topic>-spec.md`) and reviewed before any test or code change. A plan that exists only in conversation is not a plan. Specs carry Issue, Status, Branch, a Locked decisions table, Test plan, Process, and an Amendment ledger.
- **TDD order:** Write tests first and establish RED, then implement to GREEN. Tests are the locked contract — never change tests to make an implementation pass.
- **Scaffold precedes RED:** when the suite cannot yet express itself because the implementation's names, signatures, or wiring do not exist, the minimal structural scaffold lands first — enough for collection to succeed and every test to fail on its assertion or an explicit not-implemented placeholder, never on an import or attribute error. The scaffold carries no behavior, and the spec pins its names and signatures: anything the scaffold must invent is a spec amendment first. Scaffold is its own gate.
- **Phase order:** spec → scaffold → RED tests → GREEN code → user-facing docs (README, `docs/configuration-spec.md`, `AGENTS.md`) → finish. Each transition is a gate.
- **Phase transitions are user-granted:** RED→GREEN and every other phase transition (including RED re-entries) happen only on the user's explicit approval. Passing tests, complete artifacts, or verification establish exit-eligibility only — never the transition. The agent does not self-certify phases; until the user approves the move, the current phase stands however complete its work looks.
- **RED contract gaps:** If RED exposes a legitimate contract gap, stop and surface it. With user approval, amend the test, then stop again for user approval of the amended test before resuming GREEN.
- **The spec never lies:** a legitimate design change is written into the spec, and recorded in its Amendment ledger, before it is applied to tests or code. If the tests or code contradict the spec, that is a defect to fix in the current phase, not something to reconcile in a later docs pass. A new spec or amendment names the existing spec text it supersedes.
- **Stop gates:** User-held review checkpoints. After each substantive stage, stop for user review/approval. Final review and commit are performed by the user.
- **No commits:** Unless you are the @commit agent, never commit, push, or stage-then-commit. Automated checks and delegate reports do not constitute user approval.
- **Delegation tiers:** @lint and @commit are specialists and receive outcomes only — @commit is never without being explicitly directed by the user. @coder and @explore are generalists and may receive precise specifications.
- **Unattended variant:** An opt-in unattended in-branch loop for feature/fix work is defined below (Unattended Workflow). It starts only on your explicit direction and overrides only the stop gates and the per-phase/per-commit approvals; everything else in this section stands.

## Issue Branch Workflow

**IMPORTANT: Use the helper script `scripts/issue-branch` for all issue-related operations.**
Do not manually run git commands for creating issue branches, bumping versions, or merging.
The suite is the shared `repo-mgmt-scripts` submodule, referenced via symlinks in
`scripts/` and configured by `scripts/project_settings.sh`. After a fresh clone:
`git submodule update --init`.

- **Creating issue branches:** `scripts/issue-branch create <type> <issue-number> <short-slug>` (types: `feature|fix|docs|refactor|test|chore`; branches are `dev/<issue>-<short-slug>`)
- **Finishing and merging:** `scripts/issue-branch finish` — runs tests, promotes the changelog, merges `--no-ff` into `main`, and tags; there is no separate manual merge
- **Cutting a release without an issue:** `scripts/issue-branch release` (main-only; never mutates the version — bump the version in `src/rag_mcp/__about__.py` first if needed)
- **Checking status:** `scripts/issue-branch status`
- **Agent boundaries:** create/switch local branches and local feature worktrees only; never push; never pass `--skip-tests`/`--skip-changelog`; the helper's commits are user-directed
- **Version truth:** `src/rag_mcp/__about__.py`; never bump the version in `pyproject.toml`

For full documentation, see `docs/issue-branch-workflow.md`.

## Unattended Workflow (opt-in)

An opt-in second workflow for feature/fix work: an interactive setup, then
an unattended in-branch loop modeled on the mock-cli-framework workflow.
It replaces the stop gates and the per-phase/per-commit user approvals
with a single user-granted entry (you flip the session into auto mode);
everything else in the Enforced Workflow stands.

**Entry (interactive).** You describe a fix or enhancement, or point at a
GitHub issue (`gh issue view`). The agent investigates and asks until
everything needed is in hand. Unattended mode starts only on your explicit
direction — the agent never self-enters.

**Branch setup (interactive, user-directed).**

One-time prerequisite, first unattended run in this repo:
`git config extensions.worktreeConfig true` (per-worktree config
requires it).

1. Main checkout: `scripts/issue-branch create <type> <issue-number> <short-slug>`
   — creates `dev/<issue>-<short-slug>` and commits the dev version as the
   branch's first commit.
2. `git switch main`, then
   `git worktree add ../rag-mcp-<issue>-<short-slug> dev/<issue>-<short-slug>`.
   A sandboxed session may be unable to write sibling directories (EPERM);
   in that case create the worktree with the host's built-in tooling —
   OpenCode's `worktree_create` places it under
   `~/.local/share/opencode/worktree/<id>/<name>` — and adapt the
   finish-step paths below to the actual location. (Issue #7's run used
   `~/.local/share/opencode/worktree/56b801/rag-mcp-7-embed-batching`.)
3. Move the session into the worktree; it becomes the working directory.
4. In the worktree: `git config --worktree commit.gpgsign false` (commits
   must not prompt in auto mode), then a worktree-local venv:
   `python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"`
   (`run-tests.sh` prefers the local `.venv`).
5. `git submodule update --init` if the `scripts/` symlinks dangle —
   worktrees do not auto-checkout submodules. Needed only for the
   issue-branch tooling, not the loop itself.

**Unattended run (session in auto mode).**

1. Write the spec (`docs/<topic>-spec.md`: objective, locked decisions,
   test plan, process, amendment ledger) and commit it via the commit
   subagent. The spec is authored during the run, not pre-approved; amend
   it via its ledger when a decision changes. The spec never lies.
2. Plan small chunks — one behavior each, each independently checkable.
3. Per chunk:
   - RED: tests first, via the test subagent (`./scripts/run-tests.sh -q`).
     Failures must be assertion failures from missing behavior — not
     collection errors, typos, or broken tests.
   - Commit the failing tests via the commit subagent (scope: the test
     files).
   - Implement the chunk; smallest correct change.
   - Verify: `./scripts/run-tests.sh -q` (test subagent) plus
     `pre-commit run --all-files`.
   - Commit the implementation via the commit subagent.
4. User-facing docs follow the code: README.md,
   `docs/configuration-spec.md`, `CHANGELOG.md` `[Unreleased]`,
   `AGENTS.md` when guidance changes.

**Standing rules during the unattended run:**

- Every commit goes through the commit subagent; never `git commit`
  yourself. Per-commit approval is the standing auto-mode entry.
- Never modify an existing committed test to make code pass. If the change
  would require altering an existing test's contract, stop the run and
  flag it at handoff.
- Never edit feature code from the main checkout; never change signing
  config globally or in the main checkout.
- Never push; never pass `--skip-tests`/`--skip-changelog`; no merges,
  tags, or releases; version truth stays in `src/rag_mcp/__about__.py`.

**Handoff.** The agent stops and reports: branch, worktree path, commit
list, final test and pre-commit results, spec location, and the finish
steps.

**Finish (user only).** From the main checkout:
`git worktree remove ../rag-mcp-<issue>-<short-slug>` →
`git switch dev/<issue>-<short-slug>` → `scripts/issue-branch finish`
(test gate, rebase, changelog promotion, dev-suffix strip, `--no-ff` merge,
tag) → `scripts/deletebranch`, back on `main`.
