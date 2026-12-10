"""Tests for rag_mcp.config module."""
from pathlib import Path

import pytest

from rag_mcp import config


def _write_project_config(directory: Path, text: str) -> Path:
    """Write a .rag-mcp.toml in ``directory`` and return its path."""
    path = directory / config.PROJECT_CONFIG_FILENAME
    path.write_text(text)
    return path


def _write_global_config(directory: Path, text: str) -> Path:
    """Write a config.toml under ``directory`` and return its path."""
    path = directory / "config.toml"
    path.write_text(text)
    return path


def _no_default_config(monkeypatch, tmp_path: Path) -> None:
    """Point the default global config location at an empty tmp dir."""
    monkeypatch.setattr(
        config.platformdirs, "user_config_dir", lambda *a, **k: str(tmp_path / "cfg")
    )


def _no_project_config(monkeypatch, tmp_path: Path) -> None:
    """Point cwd at a tmp dir with no project config."""
    empty = tmp_path / "empty"
    empty.mkdir(exist_ok=True)
    monkeypatch.chdir(empty)


def test_load_config_defaults_with_project_file(monkeypatch, tmp_path):
    """Project file provides persist_dir; embeddings/ingest fall back to built-in defaults."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(tmp_path, f'[chroma]\npersist_dir = "{db}"\n')
    monkeypatch.chdir(tmp_path)

    cfg = config.load_config(environ={})
    assert cfg.embeddings_host == "http://localhost:11434"
    assert cfg.embeddings_model == "nomic-embed-text"
    assert cfg.chroma_persist_dir == str(db)
    assert cfg.ingest_dir is None
    assert cfg.ingest_collection == "default"


def test_missing_persist_dir_raises(monkeypatch, tmp_path):
    """No project file and no env raises ValueError."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)

    with pytest.raises(ValueError, match="chroma.persist_dir"):
        config.load_config(environ={})


def test_global_embeddings_overrides_defaults(monkeypatch, tmp_path):
    """Global config.toml supplies [embeddings]; chroma comes from project file."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    global_path = _write_global_config(
        tmp_path,
        '[embeddings]\nhost = "http://global-host"\nmodel = "global-model"\n',
    )
    _write_project_config(tmp_path, f'[chroma]\npersist_dir = "{db}"\n')
    monkeypatch.chdir(tmp_path)

    cfg = config.load_config(config_path=str(global_path), environ={})
    assert cfg.embeddings_host == "http://global-host"
    assert cfg.embeddings_model == "global-model"
    assert cfg.chroma_persist_dir == str(db)


def test_global_chroma_ignored(monkeypatch, tmp_path):
    """[chroma] in global config.toml is ignored; project file is required."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    global_path = _write_global_config(
        tmp_path, f'[chroma]\npersist_dir = "{db}"\n'
    )
    monkeypatch.chdir(tmp_path)

    with pytest.raises(ValueError, match="chroma.persist_dir"):
        config.load_config(config_path=str(global_path), environ={})


def test_project_embeddings_overrides_global(monkeypatch, tmp_path):
    """Project [embeddings] overrides global [embeddings]."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    global_path = _write_global_config(
        tmp_path, '[embeddings]\nhost = "http://global"\nmodel = "global"\n'
    )
    _write_project_config(
        tmp_path,
        f'[embeddings]\nmodel = "project-model"\n[chroma]\npersist_dir = "{db}"\n',
    )
    monkeypatch.chdir(tmp_path)

    cfg = config.load_config(config_path=str(global_path), environ={})
    assert cfg.embeddings_host == "http://global"
    assert cfg.embeddings_model == "project-model"


def test_env_overrides_project_and_global(monkeypatch, tmp_path):
    """RAG_MCP_* env vars beat both config files."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    global_path = _write_global_config(
        tmp_path, '[embeddings]\nhost = "http://global"\nmodel = "global"\n'
    )
    _write_project_config(
        tmp_path,
        f'[embeddings]\nmodel = "project-model"\n[chroma]\npersist_dir = "{db}"\n',
    )
    monkeypatch.chdir(tmp_path)

    cfg = config.load_config(
        config_path=str(global_path),
        environ={
            "RAG_MCP_EMBEDDINGS_HOST": "http://env-host",
            "RAG_MCP_EMBEDDINGS_MODEL": "env-model",
        },
    )
    assert cfg.embeddings_host == "http://env-host"
    assert cfg.embeddings_model == "env-model"


def test_env_provides_persist_dir_without_project_file(monkeypatch, tmp_path):
    """An env var can satisfy persist_dir without a project file."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"

    cfg = config.load_config(
        environ={"RAG_MCP_CHROMA_PERSIST_DIR": str(db)},
    )
    assert cfg.chroma_persist_dir == str(db)


def test_project_config_discovered_via_cwd_walk_up(monkeypatch, tmp_path):
    """A .rag-mcp.toml in an ancestor directory is discovered."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(tmp_path, f'[chroma]\npersist_dir = "{db}"\n')

    sub = tmp_path / "sub" / "deeper"
    sub.mkdir(parents=True)
    monkeypatch.chdir(sub)

    cfg = config.load_config(environ={})
    assert cfg.chroma_persist_dir == str(db)


def test_project_config_not_found_no_walk_up_match(monkeypatch, tmp_path):
    """With no project file anywhere in the walk-up, config requires env vars."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)

    with pytest.raises(ValueError, match="chroma.persist_dir"):
        config.load_config(environ={})


def test_relative_persist_dir_resolves_to_project_root(monkeypatch, tmp_path):
    """A relative persist_dir in the project file resolves under the project root."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    _write_project_config(tmp_path, '[chroma]\npersist_dir = "./store"\n')
    monkeypatch.chdir(tmp_path)

    cfg = config.load_config(environ={})
    assert cfg.chroma_persist_dir == str((tmp_path / "store").resolve())


def test_relative_ingest_dir_resolves_to_project_root(monkeypatch, tmp_path):
    """A relative ingest directory resolves under the project root."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    docs = tmp_path / "docs"
    docs.mkdir()
    _write_project_config(
        tmp_path,
        '[chroma]\npersist_dir = "./store"\n[ingest]\ndirectory = "./docs"\n',
    )
    monkeypatch.chdir(tmp_path)

    cfg = config.load_config(environ={})
    assert cfg.ingest_dir == str(docs.resolve())


def test_relative_path_escaping_project_root_raises(monkeypatch, tmp_path):
    """A relative path outside the project root raises ValueError."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    _write_project_config(tmp_path, '[chroma]\npersist_dir = "../escape"\n')
    monkeypatch.chdir(tmp_path)

    with pytest.raises(ValueError, match="escapes project root"):
        config.load_config(environ={})


def test_relative_env_persist_dir_without_project_root_raises(monkeypatch, tmp_path):
    """A relative RAG_MCP_CHROMA_PERSIST_DIR with no project file raises."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)

    with pytest.raises(ValueError, match="requires a project root"):
        config.load_config(environ={"RAG_MCP_CHROMA_PERSIST_DIR": "./db"})


def test_absolute_path_works_without_project_file(monkeypatch, tmp_path):
    """An absolute path env var works even without a project file."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"

    cfg = config.load_config(
        environ={"RAG_MCP_CHROMA_PERSIST_DIR": str(db)},
    )
    assert cfg.chroma_persist_dir == str(db.resolve())


def test_tilde_expansion_in_project_file(monkeypatch, tmp_path):
    """~ in the project file's persist_dir expands using HOME."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    home_db = tmp_path / "db"
    _write_project_config(tmp_path, '[chroma]\npersist_dir = "~/db"\n')
    monkeypatch.chdir(tmp_path)

    cfg = config.load_config(environ={})
    assert cfg.chroma_persist_dir == str(home_db)


def test_tilde_expansion_in_env(monkeypatch, tmp_path):
    """~ in RAG_MCP_CHROMA_PERSIST_DIR expands using HOME."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    home_db = tmp_path / "db"

    cfg = config.load_config(
        environ={"RAG_MCP_CHROMA_PERSIST_DIR": "~/db"},
    )
    assert cfg.chroma_persist_dir == str(home_db)


def test_rag_mcp_config_missing_file_raises(tmp_path):
    """Explicit RAG_MCP_CONFIG pointing at a missing file raises ValueError."""
    with pytest.raises(ValueError):
        config.load_config(
            config_path=None,
            environ={"RAG_MCP_CONFIG": str(tmp_path / "nope.toml")},
        )


def test_invalid_global_toml_raises(tmp_path):
    """Malformed global TOML raises ValueError."""
    path = tmp_path / "bad.toml"
    path.write_text("this is not [valid toml")
    with pytest.raises(ValueError):
        config.load_config(config_path=str(path), environ={})


def test_invalid_project_toml_raises(monkeypatch, tmp_path):
    """Malformed project TOML raises ValueError."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    _write_project_config(tmp_path, "this is not [valid toml")
    monkeypatch.chdir(tmp_path)

    with pytest.raises(ValueError):
        config.load_config(environ={})


def test_invalid_host_raises(monkeypatch, tmp_path):
    """A non-URL embeddings host raises ValueError."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(
        tmp_path,
        f'[embeddings]\nhost = "not a url"\n[chroma]\npersist_dir = "{db}"\n',
    )
    monkeypatch.chdir(tmp_path)

    with pytest.raises(ValueError):
        config.load_config(environ={})


def test_empty_model_raises(monkeypatch, tmp_path):
    """An empty embeddings model raises ValueError."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(
        tmp_path,
        f'[embeddings]\nmodel = ""\n[chroma]\npersist_dir = "{db}"\n',
    )
    monkeypatch.chdir(tmp_path)

    with pytest.raises(ValueError):
        config.load_config(environ={})


def test_missing_ingest_dir_raises(monkeypatch, tmp_path):
    """An ingest directory that does not exist raises ValueError."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    missing = tmp_path / "nope"
    _write_project_config(
        tmp_path,
        f'[chroma]\npersist_dir = "{db}"\n[ingest]\ndirectory = "{missing}"\n',
    )
    monkeypatch.chdir(tmp_path)

    with pytest.raises(ValueError):
        config.load_config(environ={})


def test_get_config_caches(monkeypatch, tmp_path):
    """get_config() loads once and returns the cached instance."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(tmp_path, f'[chroma]\npersist_dir = "{db}"\n')
    monkeypatch.chdir(tmp_path)

    monkeypatch.setattr(config, "_config", None)
    assert config.get_config() is config.get_config()


def test_load_config_ingest_patterns_loaded_from_project_file(monkeypatch, tmp_path):
    """Project [ingest] patterns is loaded into cfg.ingest_patterns."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(
        tmp_path,
        f'[chroma]\npersist_dir = "{db}"\n[ingest]\npatterns = ["!private/**"]\n',
    )
    monkeypatch.chdir(tmp_path)

    cfg = config.load_config(environ={})
    assert cfg.ingest_patterns == ["!private/**"]


def test_load_config_ingest_patterns_defaults_to_none(monkeypatch, tmp_path):
    """Absent [ingest] patterns defaults to None."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(tmp_path, f'[chroma]\npersist_dir = "{db}"\n')
    monkeypatch.chdir(tmp_path)

    cfg = config.load_config(environ={})
    assert cfg.ingest_patterns is None


def test_load_config_ingest_patterns_rejects_non_list(monkeypatch, tmp_path):
    """Bare string for ingest.patterns raises ValueError."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(
        tmp_path,
        f'[chroma]\npersist_dir = "{db}"\n[ingest]\npatterns = "private/**"\n',
    )
    monkeypatch.chdir(tmp_path)

    with pytest.raises(ValueError):
        config.load_config(environ={})


def test_load_config_ingest_patterns_rejects_non_string_element(monkeypatch, tmp_path):
    """Non-string element in ingest.patterns raises ValueError."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(
        tmp_path,
        f'[chroma]\npersist_dir = "{db}"\n[ingest]\npatterns = [1]\n',
    )
    monkeypatch.chdir(tmp_path)

    with pytest.raises(ValueError):
        config.load_config(environ={})


def test_load_config_ingest_patterns_rejects_bare_negation(monkeypatch, tmp_path):
    """Bare '!' in ingest.patterns raises ValueError."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(
        tmp_path,
        f'[chroma]\npersist_dir = "{db}"\n[ingest]\npatterns = ["!"]\n',
    )
    monkeypatch.chdir(tmp_path)

    with pytest.raises(ValueError):
        config.load_config(environ={})


def test_load_config_ingest_patterns_rejects_empty_string(monkeypatch, tmp_path):
    """Empty string in ingest.patterns raises ValueError."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(
        tmp_path,
        f'[chroma]\npersist_dir = "{db}"\n[ingest]\npatterns = [""]\n',
    )
    monkeypatch.chdir(tmp_path)

    with pytest.raises(ValueError):
        config.load_config(environ={})


def test_load_config_ingest_patterns_allows_empty_list(monkeypatch, tmp_path):
    """Empty list for ingest.patterns is stored as []."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(
        tmp_path,
        f'[chroma]\npersist_dir = "{db}"\n[ingest]\npatterns = []\n',
    )
    monkeypatch.chdir(tmp_path)

    cfg = config.load_config(environ={})
    assert cfg.ingest_patterns == []


def test_load_config_rejects_ingest_patterns_in_global_config(monkeypatch, tmp_path):
    """[ingest] patterns in global config.toml raises ValueError (project-local only)."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    global_path = _write_global_config(
        tmp_path,
        '[ingest]\npatterns = ["!private/**"]\n',
    )
    _write_project_config(tmp_path, f'[chroma]\npersist_dir = "{db}"\n')
    monkeypatch.chdir(tmp_path)

    with pytest.raises(ValueError):
        config.load_config(config_path=str(global_path), environ={})


def test_load_config_watch_defaults(monkeypatch, tmp_path):
    """ingest.watch defaults to True and watch_interval to 30 when unset."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(tmp_path, f'[chroma]\npersist_dir = "{db}"\n')
    monkeypatch.chdir(tmp_path)

    cfg = config.load_config(environ={})
    assert cfg.ingest_watch is True
    assert cfg.ingest_watch_interval == 30


def test_project_watch_settings_parsed(monkeypatch, tmp_path):
    """Project [ingest] watch / watch_interval are parsed from .rag-mcp.toml."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    docs = tmp_path / "docs"
    docs.mkdir()
    db = tmp_path / "db"
    _write_project_config(
        tmp_path,
        f'[chroma]\npersist_dir = "{db}"\n'
        f'[ingest]\ndirectory = "{docs}"\nwatch = false\nwatch_interval = 10\n',
    )
    monkeypatch.chdir(tmp_path)

    cfg = config.load_config(environ={})
    assert cfg.ingest_watch is False
    assert cfg.ingest_watch_interval == 10


def test_watch_env_overrides_project_file(monkeypatch, tmp_path):
    """RAG_MCP_INGEST_WATCH / RAG_MCP_INGEST_WATCH_INTERVAL beat the project file."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    docs = tmp_path / "docs"
    docs.mkdir()
    db = tmp_path / "db"
    _write_project_config(
        tmp_path,
        f'[chroma]\npersist_dir = "{db}"\n'
        f'[ingest]\ndirectory = "{docs}"\nwatch = false\nwatch_interval = 10\n',
    )
    monkeypatch.chdir(tmp_path)

    cfg = config.load_config(
        environ={
            "RAG_MCP_INGEST_WATCH": "true",
            "RAG_MCP_INGEST_WATCH_INTERVAL": "5",
        }
    )
    assert cfg.ingest_watch is True
    assert cfg.ingest_watch_interval == 5
    assert isinstance(cfg.ingest_watch_interval, int)


def test_watch_env_invalid_bool_raises(monkeypatch, tmp_path):
    """RAG_MCP_INGEST_WATCH accepts only true/false (case-insensitive) and raises otherwise."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(tmp_path, f'[chroma]\npersist_dir = "{db}"\n')
    monkeypatch.chdir(tmp_path)

    with pytest.raises(ValueError, match="RAG_MCP_INGEST_WATCH"):
        config.load_config(environ={"RAG_MCP_INGEST_WATCH": "yes"})


def test_watch_env_empty_string_raises(monkeypatch, tmp_path):
    """An empty-string RAG_MCP_INGEST_WATCH is invalid, not unset (amendment 3)."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(tmp_path, f'[chroma]\npersist_dir = "{db}"\n')
    monkeypatch.chdir(tmp_path)

    with pytest.raises(ValueError, match="RAG_MCP_INGEST_WATCH"):
        config.load_config(environ={"RAG_MCP_INGEST_WATCH": ""})


def test_watch_interval_env_invalid_values_raise(monkeypatch, tmp_path):
    """RAG_MCP_INGEST_WATCH_INTERVAL must parse to a positive integer."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(tmp_path, f'[chroma]\npersist_dir = "{db}"\n')
    monkeypatch.chdir(tmp_path)

    for bad in ["0", "-3", "abc"]:
        with pytest.raises(ValueError, match="ingest.watch_interval"):
            config.load_config(
                environ={"RAG_MCP_INGEST_WATCH_INTERVAL": bad}
            )


def test_project_watch_interval_invalid_values_raise(monkeypatch, tmp_path):
    """[ingest] watch_interval must be a positive integer (zero, negative, non-int raise)."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    docs = tmp_path / "docs"
    docs.mkdir()
    db = tmp_path / "db"
    monkeypatch.chdir(tmp_path)

    for bad_toml in (
        f'[chroma]\npersist_dir = "{db}"\n[ingest]\ndirectory = "{docs}"\nwatch_interval = 0\n',
        f'[chroma]\npersist_dir = "{db}"\n[ingest]\ndirectory = "{docs}"\nwatch_interval = -3\n',
        f'[chroma]\npersist_dir = "{db}"\n[ingest]\ndirectory = "{docs}"\nwatch_interval = "ten"\n',
        f'[chroma]\npersist_dir = "{db}"\n[ingest]\ndirectory = "{docs}"\nwatch_interval = 2.5\n',
    ):
        _write_project_config(tmp_path, bad_toml)
        with pytest.raises(ValueError, match="ingest.watch_interval"):
            config.load_config(environ={})


def test_project_watch_non_bool_raises(tmp_path, monkeypatch):
    """[ingest] watch must be a bool — TOML strings like "yes" reject with ValueError."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    monkeypatch.chdir(tmp_path)
    _write_project_config(
        tmp_path,
        f'[chroma]\npersist_dir = "{db}"\n[ingest]\ndirectory = "docs"\nwatch = "yes"\n',
    )

    with pytest.raises(ValueError, match="ingest.watch"):
        config.load_config(environ={})


def test_logging_path_defaults_to_project_root(monkeypatch, tmp_path):
    """With a project file and no [logging] table, the path is <root>/.rag-mcp.log."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(tmp_path, f'[chroma]\npersist_dir = "{db}"\n')
    monkeypatch.chdir(tmp_path)

    cfg = config.load_config(environ={})
    assert cfg.logging_path == str((tmp_path / ".rag-mcp.log").resolve())


def test_logging_path_relative_resolves_to_project_root(monkeypatch, tmp_path):
    """A relative [logging] path resolves under the project root."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(
        tmp_path,
        f'[chroma]\npersist_dir = "{db}"\n[logging]\npath = "logs/rag.log"\n',
    )
    monkeypatch.chdir(tmp_path)

    cfg = config.load_config(environ={})
    assert cfg.logging_path == str((tmp_path / "logs" / "rag.log").resolve())


def test_logging_path_absolute_used_as_is(monkeypatch, tmp_path):
    """An absolute [logging] path is accepted even outside the project root."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    dest = tmp_path / "elsewhere" / "rag.log"
    _write_project_config(
        tmp_path,
        f'[chroma]\npersist_dir = "{db}"\n[logging]\npath = "{dest}"\n',
    )
    monkeypatch.chdir(tmp_path)

    cfg = config.load_config(environ={})
    assert cfg.logging_path == str(dest.resolve())


def test_logging_path_env_overrides_project_file(monkeypatch, tmp_path):
    """RAG_MCP_LOGGING_PATH wins over the [logging] table."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(
        tmp_path,
        f'[chroma]\npersist_dir = "{db}"\n[logging]\npath = "file.log"\n',
    )
    monkeypatch.chdir(tmp_path)
    dest = tmp_path / "env.log"

    cfg = config.load_config(environ={"RAG_MCP_LOGGING_PATH": str(dest)})
    assert cfg.logging_path == str(dest.resolve())


def test_logging_path_escaping_root_raises(monkeypatch, tmp_path):
    """A relative [logging] path escaping the project root raises ValueError."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(
        tmp_path,
        f'[chroma]\npersist_dir = "{db}"\n[logging]\npath = "../outside.log"\n',
    )
    monkeypatch.chdir(tmp_path)

    with pytest.raises(ValueError, match="escapes project root"):
        config.load_config(environ={})


def test_logging_path_empty_and_non_string_raise(monkeypatch, tmp_path):
    """Empty and non-string [logging] paths raise ValueError naming logging.path."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    monkeypatch.chdir(tmp_path)

    for bad in ('[logging]\npath = ""\n', "[logging]\npath = 42\n"):
        _write_project_config(tmp_path, f'[chroma]\npersist_dir = "{db}"\n' + bad)
        with pytest.raises(ValueError, match="logging.path"):
            config.load_config(environ={})


def test_logging_path_defaults_to_cwd_without_project_file(monkeypatch, tmp_path):
    """With no project file, the default log path resolves under the cwd."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    work = tmp_path / "empty"
    monkeypatch.chdir(work)

    cfg = config.load_config(environ={"RAG_MCP_CHROMA_PERSIST_DIR": str(db)})
    assert cfg.logging_path == str((work / ".rag-mcp.log").resolve())


def test_load_config_rejects_logging_in_global_config(monkeypatch, tmp_path):
    """[logging] in global config.toml raises ValueError (project-local only)."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    global_path = _write_global_config(
        tmp_path,
        '[logging]\npath = "global.log"\n',
    )
    _write_project_config(tmp_path, f'[chroma]\npersist_dir = "{db}"\n')
    monkeypatch.chdir(tmp_path)

    with pytest.raises(ValueError, match="logging"):
        config.load_config(config_path=str(global_path), environ={})


def test_logging_non_table_raises(monkeypatch, tmp_path):
    """A non-table top-level `logging` key raises ValueError."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(
        tmp_path, f'logging = 42\n[chroma]\npersist_dir = "{db}"\n'
    )
    monkeypatch.chdir(tmp_path)

    with pytest.raises(ValueError, match="logging must be a table"):
        config.load_config(environ={})


def test_logging_enabled_defaults_to_false(monkeypatch, tmp_path):
    """With no [logging] table, logging is off — it is opt-in."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(tmp_path, f'[chroma]\npersist_dir = "{db}"\n')
    monkeypatch.chdir(tmp_path)

    cfg = config.load_config(environ={})
    assert cfg.logging_enabled is False


def test_logging_enabled_true_in_project_file(monkeypatch, tmp_path):
    """[logging] enabled = true turns logging on."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(
        tmp_path,
        f'[chroma]\npersist_dir = "{db}"\n[logging]\nenabled = true\n',
    )
    monkeypatch.chdir(tmp_path)

    cfg = config.load_config(environ={})
    assert cfg.logging_enabled is True


def test_logging_enabled_env_enables_logging(monkeypatch, tmp_path):
    """RAG_MCP_LOGGING_ENABLED=true turns logging on with no [logging] table."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(tmp_path, f'[chroma]\npersist_dir = "{db}"\n')
    monkeypatch.chdir(tmp_path)

    cfg = config.load_config(environ={"RAG_MCP_LOGGING_ENABLED": "true"})
    assert cfg.logging_enabled is True


def test_logging_enabled_false_in_project_file(monkeypatch, tmp_path):
    """[logging] enabled = false disables logging."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(
        tmp_path,
        f'[chroma]\npersist_dir = "{db}"\n[logging]\nenabled = false\n',
    )
    monkeypatch.chdir(tmp_path)

    cfg = config.load_config(environ={})
    assert cfg.logging_enabled is False


def test_logging_enabled_env_overrides_project_file(monkeypatch, tmp_path):
    """RAG_MCP_LOGGING_ENABLED wins over the [logging] table, both ways."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(
        tmp_path,
        f'[chroma]\npersist_dir = "{db}"\n[logging]\nenabled = false\n',
    )
    monkeypatch.chdir(tmp_path)

    cfg = config.load_config(environ={"RAG_MCP_LOGGING_ENABLED": "true"})
    assert cfg.logging_enabled is True

    cfg = config.load_config(environ={"RAG_MCP_LOGGING_ENABLED": "false"})
    assert cfg.logging_enabled is False


def test_logging_enabled_env_overrides_enabled_project_file(monkeypatch, tmp_path):
    """An env value of false disables logging even when the file enables it."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(
        tmp_path,
        f'[chroma]\npersist_dir = "{db}"\n[logging]\nenabled = true\n',
    )
    monkeypatch.chdir(tmp_path)

    cfg = config.load_config(environ={"RAG_MCP_LOGGING_ENABLED": "false"})
    assert cfg.logging_enabled is False


def test_logging_enabled_non_bool_toml_raises(monkeypatch, tmp_path):
    """A non-boolean [logging] enabled raises ValueError naming logging.enabled."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    for bad in ('enabled = "yes"', "enabled = 0", "enabled = 1"):
        _write_project_config(
            tmp_path,
            f'[chroma]\npersist_dir = "{db}"\n[logging]\n{bad}\n',
        )
        monkeypatch.chdir(tmp_path)

        with pytest.raises(ValueError, match="logging.enabled"):
            config.load_config(environ={})


def test_logging_enabled_env_invalid_raises(monkeypatch, tmp_path):
    """An env value other than true/false raises ValueError naming the env var."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(tmp_path, f'[chroma]\npersist_dir = "{db}"\n')
    monkeypatch.chdir(tmp_path)

    for bad in ("yes", "", "0", "1", "maybe"):
        with pytest.raises(ValueError, match="RAG_MCP_LOGGING_ENABLED"):
            config.load_config(environ={"RAG_MCP_LOGGING_ENABLED": bad})


def test_project_root_is_config_directory(monkeypatch, tmp_path):
    """The project root is the directory holding the discovered .rag-mcp.toml."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(tmp_path, f'[chroma]\npersist_dir = "{db}"\n')
    nested = tmp_path / "a" / "b"
    nested.mkdir(parents=True)
    monkeypatch.chdir(nested)

    cfg = config.load_config(environ={})
    assert cfg.project_root == str(tmp_path.resolve())


def test_project_root_is_cwd_without_project_file(monkeypatch, tmp_path):
    """With no project file the root is the process cwd."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    work = tmp_path / "empty"

    cfg = config.load_config(environ={"RAG_MCP_CHROMA_PERSIST_DIR": str(db)})
    assert cfg.project_root == str(work.resolve())


def test_load_config_embeddings_batch_size_default(monkeypatch, tmp_path):
    """embeddings.batch_size defaults to 64 when unset."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(tmp_path, f'[chroma]\npersist_dir = "{db}"\n')
    monkeypatch.chdir(tmp_path)

    cfg = config.load_config(environ={})
    assert cfg.embeddings_batch_size == 64


def test_project_embeddings_batch_size_parsed(monkeypatch, tmp_path):
    """Project [embeddings] batch_size is parsed from .rag-mcp.toml."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(
        tmp_path,
        f'[embeddings]\nbatch_size = 32\n[chroma]\npersist_dir = "{db}"\n',
    )
    monkeypatch.chdir(tmp_path)

    cfg = config.load_config(environ={})
    assert cfg.embeddings_batch_size == 32


def test_global_embeddings_batch_size_parsed(monkeypatch, tmp_path):
    """Global config.toml [embeddings] batch_size is used (machine-level setting)."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    global_path = _write_global_config(
        tmp_path,
        '[embeddings]\nbatch_size = 16\n',
    )
    _write_project_config(tmp_path, f'[chroma]\npersist_dir = "{db}"\n')
    monkeypatch.chdir(tmp_path)

    cfg = config.load_config(config_path=str(global_path), environ={})
    assert cfg.embeddings_batch_size == 16


def test_project_batch_size_overrides_global_and_env_overrides_all(monkeypatch, tmp_path):
    """Precedence: default < global < project < RAG_MCP_EMBEDDINGS_BATCH_SIZE."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    global_path = _write_global_config(
        tmp_path,
        '[embeddings]\nbatch_size = 16\n',
    )
    _write_project_config(
        tmp_path,
        f'[embeddings]\nbatch_size = 32\n[chroma]\npersist_dir = "{db}"\n',
    )
    monkeypatch.chdir(tmp_path)

    cfg = config.load_config(config_path=str(global_path), environ={})
    assert cfg.embeddings_batch_size == 32

    cfg = config.load_config(
        config_path=str(global_path),
        environ={"RAG_MCP_EMBEDDINGS_BATCH_SIZE": "64"},
    )
    assert cfg.embeddings_batch_size == 64
    assert isinstance(cfg.embeddings_batch_size, int)


def test_env_batch_size_invalid_values_raise(monkeypatch, tmp_path):
    """RAG_MCP_EMBEDDINGS_BATCH_SIZE must parse to a positive integer."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    _write_project_config(tmp_path, f'[chroma]\npersist_dir = "{db}"\n')
    monkeypatch.chdir(tmp_path)

    for bad in ["0", "-3", "abc"]:
        with pytest.raises(ValueError, match="embeddings.batch_size"):
            config.load_config(
                environ={"RAG_MCP_EMBEDDINGS_BATCH_SIZE": bad}
            )


def test_project_batch_size_invalid_values_raise(monkeypatch, tmp_path):
    """[embeddings] batch_size must be a positive integer (zero, negative, non-int raise)."""
    _no_default_config(monkeypatch, tmp_path)
    _no_project_config(monkeypatch, tmp_path)
    db = tmp_path / "db"
    monkeypatch.chdir(tmp_path)

    for bad_toml in (
        f'[embeddings]\nbatch_size = 0\n[chroma]\npersist_dir = "{db}"\n',
        f'[embeddings]\nbatch_size = -3\n[chroma]\npersist_dir = "{db}"\n',
        f'[embeddings]\nbatch_size = "ten"\n[chroma]\npersist_dir = "{db}"\n',
        f'[embeddings]\nbatch_size = 2.5\n[chroma]\npersist_dir = "{db}"\n',
        f'[embeddings]\nbatch_size = true\n[chroma]\npersist_dir = "{db}"\n',
    ):
        _write_project_config(tmp_path, bad_toml)
        with pytest.raises(ValueError, match="embeddings.batch_size"):
            config.load_config(environ={})
