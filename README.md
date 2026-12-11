# rag-mcp

[![CI](https://github.com/zcutlip/rag-mcp/workflows/CI/badge.svg)](https://github.com/zcutlip/rag-mcp/actions)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

An MCP server that exposes tools for ingesting document chunks and retrieving relevant context for RAG (Retrieval-Augmented Generation). Embeddings are generated via a local [Ollama](https://ollama.com) instance, and vectors are persisted in [ChromaDB](https://www.trychroma.com/).

## Prerequisites

- Python >= 3.12
- [Ollama](https://ollama.com) running locally
- The embedding model pulled: `ollama pull nomic-embed-text`

## Getting Started

### For Agents

Copy-paste this prompt to set up `rag-mcp` in a project:

```markdown
Set up the `rag-mcp` MCP server for this project:

1. Install `rag-mcp`: pipx install git+https://github.com/zcutlip/rag-mcp.git
2. From the project root, run `rag-mcp-config init` early — prefer it over hand-crafting config files.
3. Run `rag-mcp readme` and follow the README's remaining setup and client-specific guidance.
4. Offer to edit the project-local .rag-mcp.toml config file for the user.
5. Verify or reload the MCP connection.
6. Suggest to the user a few questions they can ask of the agent to tell if the rag-mcp server is functioning.

> Note: the README and the `rag://readme` resource are server setup documentation, not corpus content. For questions about the indexed corpus, use the `query_documents` tool.
```

Or if you prefer to drive yourself follow these instructions...

### For Humans

1. Meet the prerequisites: Python 3.12+, [Ollama](https://ollama.com) running locally, and the embedding model pulled (`ollama pull nomic-embed-text`).
2. Install `rag-mcp` (see [Installation](#installation)).
3. From the project root, run `rag-mcp-config init` to generate starter config files.
4. Add `.chroma/` (or your chosen `persist_dir`) and its sibling lock file `<persist_dir>.lock` to `.gitignore`.
5. Configure your coding agent (see [MCP Client Configuration](#mcp-client-configuration)).
6. Restart and verify the MCP connection.

## Installation

### End-user (pipx)

```bash
pipx install git+https://github.com/zcutlip/rag-mcp.git
```

This installs `rag-mcp` into an isolated virtual environment and makes the command available globally. If you don't use pipx:

```bash
pip install git+https://github.com/zcutlip/rag-mcp.git
```

Once the package is published to PyPI, it can be installed directly with `pipx install rag-mcp`.

### Development

```bash
python -m venv .venv
source .venv/bin/activate       # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

## Configuration

Configuration is loaded from two files with `RAG_MCP_*` environment variables
as overrides. Precedence: defaults < global file < project file < env vars.

### Global config (`config.toml`)

Holds machine-level Ollama defaults only. Located at
`platformdirs.user_config_dir("rag-mcp") / "config.toml"`, e.g.
`~/Library/Application Support/rag-mcp/config.toml` on macOS or
`~/.config/rag-mcp/config.toml` on Linux. Override with `RAG_MCP_CONFIG`.

```toml
[embeddings]
host = "http://localhost:11434"
model = "nomic-embed-text"
# Optional: max chunks per Ollama embed call. Lower it if your Ollama
# setup rejects large batches.
# batch_size = 64
```

### Project config (`.rag-mcp.toml`)

Holds project-local data settings. Discovered by walking up from the current
working directory. Commit this file in your repo for portability:

```toml
[chroma]
persist_dir = "./.chroma"

[ingest]
directory = "./docs"
collection = "default"
# Ordered include/exclude patterns (optional). Files start included; last match wins; '!' negates.
# patterns = ["!private/**", "private/keep/**"]  # exclude private/** but re-include private/keep/**
# Watch mode (optional, on by default): when [ingest] directory is set, the server
# re-syncs it every ingest_watch_interval seconds until shutdown.
# watch = false          # set false to disable the background watcher
# watch_interval = 30    # seconds between re-syncs

[logging]
# Lifecycle logging is opt-in: enabled = true turns it on (off by default).
# enabled = true
# path = "./.rag-mcp.log"   # project-local log file (default shown)
```

Relative paths in the project file resolve against the directory containing
`.rag-mcp.toml` (the project root) and must stay within it. Add `.chroma/`
(or whatever you chose) to `.gitignore`.

### Environment variables

All env vars are optional overrides. `chroma.persist_dir` is required and
must be set in `.rag-mcp.toml` or via `RAG_MCP_CHROMA_PERSIST_DIR`.

| Variable | Default | Description |
|---|---|---|
| `RAG_MCP_CONFIG` | platform config dir | Explicit global config file path |
| `RAG_MCP_EMBEDDINGS_HOST` | `http://localhost:11434` | Embedding provider API endpoint |
| `RAG_MCP_EMBEDDINGS_MODEL` | `nomic-embed-text` | Embedding model name |
| `RAG_MCP_EMBEDDINGS_BATCH_SIZE` | `64` | Max chunks per Ollama embed call; positive integer |
| `RAG_MCP_CHROMA_PERSIST_DIR` | required | ChromaDB persistence directory |
| `RAG_MCP_INGEST_DIR` | unset (skip startup sync) | Directory of markdown files to auto-sync on server startup |
| `RAG_MCP_INGEST_COLLECTION` | `default` | Collection to sync `RAG_MCP_INGEST_DIR` into |
| `RAG_MCP_INGEST_WATCH` | `true` | Enable (`true`) or disable (`false`) continuous background re-sync; strict bool, only `true`/`false` accepted |
| `RAG_MCP_INGEST_WATCH_INTERVAL` | `30` | Seconds between background re-syncs; positive integer |
| `RAG_MCP_LOGGING_PATH` | `<project root>/.rag-mcp.log` | Project-local log file path; relative resolves inside the project root |
| `RAG_MCP_LOGGING_ENABLED` | `false` | Turn lifecycle logging on (`true`) or off (`false`); strict bool, only `true`/`false` accepted. Overrides `[logging] enabled` |

## Logging

Lifecycle logging is **off by default**. Turn it on per project with
`[logging] enabled = true` in `.rag-mcp.toml`, or per run with
`RAG_MCP_LOGGING_ENABLED=true`. While it is off, the server writes no log
file and emits no lifecycle lines — including `watch sync failed:`, so a
broken watcher stays invisible until you turn logging on. Config errors and
the zero-match `ingest.patterns` warning still go to stderr, since those are
diagnostics rather than lifecycle events.

With logging on, every lifecycle event is one line, written to stderr and
appended to a project-local log file:

```text
# stderr
rag-mcp[my-project:48213] startup sync: added=2 updated=0 deleted=0 unchanged=180

# .rag-mcp.log
2026-11-06T19:46:18.144Z pid=48213 startup sync: added=2 updated=0 deleted=0 unchanged=180
```

Line types: `project=`, `start:`, `startup sync:`, `startup sync skipped:`,
`startup sync failed:` (the startup sync runs in a background thread — the
server keeps serving, and the first watcher tick retries),
`watch sync:` (only on a tick that changed something), `watch sync skipped:`
(write lock held by another process), `watch sync failed: {exc!r}`, and
`shutdown: reason=exit|SIGTERM`. Idle ticks are silent, so a short
`watch_interval` stays quiet.

The file defaults to `.rag-mcp.log` at the project root — `[logging] path` in
`.rag-mcp.toml` or `RAG_MCP_LOGGING_PATH` — rotates to `.rag-mcp.log.1` at
1 MB, and degrades to stderr-only with a single warning if it cannot be
written. Add it to `.gitignore`.

The file line carries `pid=` rather than the full `rag-mcp[<project>:<pid>]`
tag because the file is already per project and named for the tool; the pid is
what distinguishes two sessions appending to the same file. opencode V2
(2.2.5) does not surface a local server's stderr in its own log, so this file
is the reliable history — `grep "pid=48213" .rag-mcp.log` picks out one
instance.

Multiple sessions (editor tabs) against one project are safe for writes when
every overlapping session runs this lock-aware build: each write try-acquires
an advisory lock (`<persist_dir>.lock`, created next to the persist dir), a
losing session's startup sync or watch tick skips and retries, and the
manual write tools report transient lock contention instead of racing the
winner.

## Initialize a starter config

The `rag-mcp-config` utility writes starter config files for both global and project-local settings:

```bash
rag-mcp-config init
```

This creates:
- **Global config** at the platform default location (e.g., `~/.config/rag-mcp/config.toml` on Linux) with `[embeddings]` defaults
- **Project config** at `<cwd>/.rag-mcp.toml` with `[chroma]` and `[ingest]` templates (including commented examples)

If either file already exists, it's skipped with a note. The command is idempotent — safe to run multiple times.

The command reports each path it writes or skips. `rag-mcp --help` prints server
usage without loading configuration or starting the MCP server. `rag-mcp --version` and `rag-mcp-config --version` print the package version and exit. If startup
configuration is missing or invalid, `rag-mcp` reports the error on stderr and
suggests running `rag-mcp-config init`.

To give an MCP client or coding agent the project guidance directly, run:

```bash
rag-mcp readme
```

This prints the README and exits without loading configuration or starting the
MCP server.

## Server Metadata and Resources

The MCP server exposes metadata and a self-documentation resource to help agents discover and use it effectively:

- **Server instructions** guide agents toward `query_documents` for corpus questions
- **`rag://readme` resource** provides the full README for agents to read at runtime
- **Tool descriptions** explicitly identify `query_documents` as the primary tool for answering questions about the indexed corpus

When an agent connects to `rag-mcp`, it can:
1. Read server instructions to understand the server's purpose
2. List resources to discover `rag://readme`
3. Read the README resource for detailed usage guidance
4. Use `query_documents` to answer questions about the corpus

## MCP Client Configuration

Register `rag-mcp` as a server in your MCP client. The recommended setup
is to commit a `.rag-mcp.toml` in each project and have the client launch
the server from the project root so cwd-walk-up finds it.

### Claude Code

Project-scoped `.mcp.json` in the repo root:

```json
{
  "mcpServers": {
    "rag": {
      "command": "rag-mcp"
    }
  }
}
```

### OpenCode

`opencode.json` (or `.jsonc`):

```jsonc
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "rag": {
      "type": "local",
      "command": ["rag-mcp"],
      "cwd": "."
    }
  }
}
```

### oh-my-pi (OMP)

Add a project-scoped `.omp/mcp.json` in the repo root:

```json
{
  "$schema": "https://raw.githubusercontent.com/can1357/oh-my-pi/main/packages/coding-agent/src/config/mcp-schema.json",
  "mcpServers": {
    "rag": {
      "type": "stdio",
      "command": "rag-mcp",
      "cwd": "."
    }
  }
}
```

Launch OMP from the project root so `cwd: "."` resolves there and the
cwd-walk-up finds `.rag-mcp.toml`. Inside OMP, use `/mcp reload` after
editing, `/mcp list` to confirm the `rag` server came from `.omp/mcp.json`,
and `/mcp test rag` to verify it connects.

As a fallback, OMP also auto-discovers the OpenCode `opencode.json` and
Claude Code `.mcp.json` examples above, so a project already configured for
one of those clients needs no OMP-specific config.

### Other agents

If for some reason your client or agent can't use our config file
(doesn't launch from the project root, can't write to it, etc.), set
`RAG_MCP_*` env vars explicitly. The example below uses the Claude Code
config format — adapt the `env` mapping to your client's own syntax:

```json
{
  "mcpServers": {
    "rag": {
      "command": "rag-mcp",
      "env": {
        "RAG_MCP_CHROMA_PERSIST_DIR": "/abs/path/to/project/.chroma",
        "RAG_MCP_INGEST_DIR": "/abs/path/to/project/docs"
      }
    }
  }
}
```

## Tools

### `add_documents`

Add document chunks to a collection. Accepts markdown text as-is.

**Parameters:**
- `documents` (list[str]) — document text chunks
- `ids` (list[str], optional) — explicit IDs; auto-generated if omitted
- `metadatas` (list[dict], optional) — metadata per document
- `collection` (str, default `"default"`) — target collection name

### `query_documents`

Retrieve the most relevant document chunks for a query string.

**Parameters:**
- `query` (str) — the search query
- `n_results` (int, default `5`) — number of results to return
- `collection` (str, default `"default"`) — collection to search
- `compact` (bool, default `true`) — if true, return minimal metadata per hit; if false, include full metadata

**Response format:**

Returns a structured dict with `results` and `sources` fields:

```json
{
  "results": [
    {
      "rank": 1,
      "content": "document chunk text",
      "distance": 0.123,
      "metadata": {
        "source": "path/to/file.md",
        "chunk_index": 0,
        "content_hash": "abc123"
      }
    }
  ],
  "sources": {
    "path/to/file.md": {
      "title": "Document Title",
      "url": "https://example.com",
      "tags": ["tag1", "tag2"],
      "created": "2024-01-01",
      "updated": "2024-06-01"
    }
  }
}
```

The `sources` dictionary contains deduplicated metadata from YAML frontmatter, keyed by source path. When `compact=false`, each result's `metadata` field includes the full frontmatter fields.

**YAML frontmatter support:**

Markdown files can include YAML frontmatter that will be parsed and stored as metadata:

```markdown
---
title: Document Title
url: https://example.com
tags:
  - tag1
  - tag2
created: 2024-01-01
updated: 2024-06-01
---

# Document content here
```

Supported frontmatter fields: `title`, `url`, `tags`, `created`, `updated`. The frontmatter is stripped before chunking and embedding, so it doesn't appear in the document content.

### `list_collections`

List all collection names in the vector store.

### `delete_collection`

Delete a collection and all its documents.

**Parameters:**
- `collection` (str, default `"default"`) — collection to delete

### `sync`

Re-sync the configured corpus into its collection. Reads `[ingest] directory` and `[ingest] collection` from `.rag-mcp.toml` (the single source of truth for the corpus). Safe to call repeatedly: new and changed files are chunked and (re-)embedded, unchanged files are skipped, and files removed from disk have their chunks removed from the collection. Setting `RAG_MCP_INGEST_DIR` (or `[ingest] directory`) also runs this automatically on server startup (in a background thread, so the server answers the MCP handshake while it runs), and — unless `ingest.watch = false` / `RAG_MCP_INGEST_WATCH=false` — keeps it re-syncing in the background every `ingest.watch_interval` seconds (default 30) until the server shuts down. No parameters.

**Parameters:** None — corpus is defined in config.

## Development

```bash
./scripts/run-tests.sh            # run tests (never pytest directly)
```

## FAQ

### What file types can I index?

Directory sync (`sync` and `RAG_MCP_INGEST_DIR` auto-ingest) indexes Markdown only — `.md` and `.markdown`, recursively.

Text-like files (.txt/.rst/.mdx) would be trivial — binary types like PDF/DOCX need a text-extraction dependency and a small ingest redesign. Native extractors are doable and under consideration. They would likely be behind an opt-in dependency so the base install stays lean.

## License

[MIT](LICENSE) © 2026 Zachary Cutlip
