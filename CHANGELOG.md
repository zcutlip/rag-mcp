# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [2.3.2] - 2026-12-10

### Added

- `[embeddings] batch_size` (TOML) and `RAG_MCP_EMBEDDINGS_BATCH_SIZE` (env) —
  max chunks per Ollama embed call, default `64`; the `start:` lifecycle line
  reports the effective value as `embed_batch_size=<n>`.
- `rag-mcp-config init`'s global template now carries a commented
  `batch_size` example.

### Fixed

- Startup auto-ingest over a large corpus no longer kills the server when
  Ollama rejects an oversized single embed call (issue #7). Sync passes now
  embed and upsert in consecutive batches (default 64), so a rejection degrades
  to a failed batch: earlier batches persist, and the next pass resumes from
  the stored hashes. The startup sync itself runs in a background thread — the
  MCP handshake completes immediately, and a failed startup sync logs
  `startup sync failed: …` (naming the failing batch and the setting to tune)
  while the server keeps serving; the first watcher tick retries it.

## [2.3.1.post0] - 2026-11-23

### _Chore_

- Cleaned up imports with isort multiline config

## [2.3.1] - 2026-11-22

### _Added_

- Cross-process write lock (filelock) serializing writes on one persist
  dir — losing startup/watch syncs skip and retry, manual tools raise a
  transient `WriteLockHeldError`.

### Fixed

- Concurrent Chroma writers on a shared persist dir can no longer corrupt
  the index (issue #5): one writer at a time, kernel-released on holder
  death, no cleanup commands.

## [2.3.0] - 2026-11-18

### Added

- Lifecycle logging for the server and the ingest watcher, on stderr and in a
  project-local log file (closes #6).
- Lifecycle logging is opt-in: turn it on per project with
  `[logging] enabled = true` in `.rag-mcp.toml` or `RAG_MCP_LOGGING_ENABLED=true`.
  Off by default — no log file is created and no lifecycle lines are emitted.
- Log file defaults to `.rag-mcp.log` at the project root; set it with
  `[logging] path` in `.rag-mcp.toml` or `RAG_MCP_LOGGING_PATH`. Project-local
  only — `[logging]` in the global config raises.
- Log lines: `project=`, `start:` with the resolved config, `startup sync:`
  and `watch sync:` counts, `watch sync failed:`, and
  `shutdown: reason=exit|SIGTERM`.
- Idle watcher ticks stay silent; only a tick that changed something logs.
- stderr lines are prefixed `rag-mcp[<project-dir>:<pid>]`; file lines carry an
  ISO-8601 UTC timestamp and `pid=`.
- The log file rotates to `.1` at 1 MB and degrades to stderr-only with one
  warning when unwritable.

## [2.2.0] - 2026-11-02

### Added

- Background ingest watcher: with `[ingest] directory` set, the server
  re-syncs in the background every `ingest.watch_interval` seconds (default
  30; `ingest.watch = false` disables). Unchanged files skip re-embedding via
  content-hash comparison; failed ticks log to stderr and retry next tick.
  (closes #1)

### Changed

- Adopted the shared repo-mgmt-scripts issue/branch/tag/release workflow as a
  git submodule, replacing the bespoke `scripts/issue-branch.sh`. Branch
  template is `dev/<issue>-<short-slug>` (no type prefix; type is the `create`
  argument and sets the bump level). Version truth moved from
  `src/rag_mcp/__init__.py` to `src/rag_mcp/__about__.py` (`__init__.py`
  re-exports `__version__`).

### Fixed

- Frontmatter fields can no longer displace reserved sync keys: `source`,
  `content_hash`, and `chunk_index` are set after the frontmatter spread, so
  an Obsidian-style `source:` URL no longer mislabels chunks, breaks
  incremental convergence, and leaves orphan rows the diff then purges every
  pass.
- Contentless files (empty after frontmatter strip) store nothing and count
  as `unchanged` instead of `added`, so repeated passes settle instead of
  re-adding forever.

## [2.1.0] - 2026-09-12

### Added

- Ordered `ingest.patterns` include/exclude filtering in `.rag-mcp.toml` (project-local `[ingest] patterns`). Files start included; patterns evaluated in order, last match wins; `!` negates. Case-insensitive `fnmatch` where `*` crosses `/` (`**` ≡ `*`). Filtered before read/hash/embed; newly excluded files delete via the existing `seen_sources` diff; zero-match patterns warn on stderr. (closes #4)
- Bare `--version` flag on `rag-mcp` and `rag-mcp-config` (prints package version, exits 0).

## [2.0.0] - 2026-08-23

### Changed

- **Breaking:** `sync_directory` MCP tool renamed to `sync` and is now no-arg — reads `[ingest] directory` and `[ingest] collection` from `.rag-mcp.toml` (single source of truth). Ad-hoc directory indexing removed. (closes #3)

## [1.0.0] - 2026-08-19

### Added

- TOML-based configuration file with `RAG_MCP_*` environment variable overrides and fail-fast validation.
- Project-local `.rag-mcp.toml` config, discovered by walking up from the current working directory. Relative paths resolve against the project root and are constrained to it.
- `rag-mcp-config` CLI utility with `init` subcommand that writes starter global and project config files. Idempotent: skips existing files with a note.
- `rag-mcp-config init` reports the path of each file it writes or skips.
- `rag-mcp readme` prints the installed project README for agents and users without starting the MCP server.
- Server metadata (title, description, version, instructions) helps agents discover and understand the server's purpose
- `rag://readme` resource exposes the project README for agents to read at runtime
- `query_documents` tool description explicitly identifies it as the primary tool for answering questions about the indexed corpus
- YAML frontmatter parsing: markdown files with YAML frontmatter (title, url, tags, created, updated) are now parsed during ingestion and stored as metadata
- `query_documents` now returns structured responses with `results` array and `sources` dictionary, replacing the previous formatted string output
- `query_documents` supports a `compact` parameter (default: true) to control metadata verbosity

### Changed

- **Breaking:** Replaced the `OLLAMA_HOST`, `OLLAMA_MODEL`, `CHROMA_PERSIST_DIR`, and `RAG_INGEST_DIR` environment variables with `RAG_MCP_*`-prefixed names (see the README).
- **Breaking:** `chroma.persist_dir` is now required; it no longer defaults to a platform user-data directory. Configure it in `.rag-mcp.toml` or via `RAG_MCP_CHROMA_PERSIST_DIR`.
- **Breaking:** Global `config.toml` reads only `[embeddings]` defaults; `[chroma]` and `[ingest]` keys there are ignored. Project-specific data belongs in `.rag-mcp.toml`.
- **Breaking:** Renamed the `[ollama]` config section to `[embeddings]` and the matching env vars `RAG_MCP_OLLAMA_HOST` / `RAG_MCP_OLLAMA_MODEL` to `RAG_MCP_EMBEDDINGS_HOST` / `RAG_MCP_EMBEDDINGS_MODEL`. The config-section rename is provider-neutral in preparation for supporting additional embedding providers; the env-var rename reflects the same.
- `rag-mcp --help` now prints usage without starting the server, and startup configuration errors are reported on stderr with initialization guidance instead of a traceback.
- Directory ingestion now receives the configured embedding host and model consistently for both MCP-triggered and startup auto-ingestion.
- **Breaking:** `query_documents` now returns a structured dict with `results` and `sources` fields instead of a formatted string. Clients expecting the old string format must be updated.

## [0.1.0] - 2026-08-15

### Added

- Initial public release.
- MCP server exposing RAG tools: `add_documents`, `query_documents`, `list_collections`, `delete_collection`, and `sync_directory`.
- Ollama-backed embeddings with configurable host (`OLLAMA_HOST`) and model (`OLLAMA_MODEL`).
- ChromaDB persistence with a platform-appropriate default state location (`platformdirs`).
- Incremental markdown directory sync, including `RAG_INGEST_DIR` startup auto-sync.
- MIT license, PyPI-ready package metadata, and GitHub Actions CI.

[0.1.0]: https://github.com/zcutlip/rag-mcp/releases/tag/v0.1.0
