"""Ordinary TOML configuration, environment overrides and bounded deployment checks."""

from importlib.resources import files
import ipaddress
import os
import sqlite3
from pathlib import Path
import tempfile
import tomllib

from pydantic import Field

from .ask import AskRuntime, ReconLimits
from .evidence import EvidenceStore
from .http_source import HttpSource, SparqlError, _contains_secret, validate_proxy, validate_url
from .ir import Boolean, Compare, Intent, Literal, Origin, SourceView, _Record
from .provider import ModelError, OpenAICompatibleProvider
from .sparql import GroundedPlan, _iri


class ConfigError(ValueError):
    pass


class ModelSettings(_Record):
    base_url: str
    name: str = Field(min_length=1)
    secret_env: str = Field(default="", pattern=r"^$|^[A-Za-z_][A-Za-z0-9_]*$")
    timeout_seconds: int = Field(default=30, ge=1, le=300)
    max_response_bytes: int = Field(default=65536, ge=1, le=1048576)
    max_tokens: int = Field(default=4096, ge=1, le=16384)


class SourceSettings(_Record):
    endpoint: str
    id: str = Field(min_length=1)
    view: str = Field(default="default", min_length=1)
    revision: str | None = None
    inference: str | None = None
    default_graph: str | None = None
    proxy: str | None = None
    mappings: str | None = None
    # Operator-authorized named graphs (configuration file only; no environment override). Absent: no graph scope.
    graphs: list[str] | None = Field(default=None, min_length=1)
    timeout_hint: bool = False  # Send the endpoint a server-side time limit (Virtuoso `timeout`); partial answers fail closed.
    indicators: str = Field(default="count", pattern=r"^(count|sample-digest|none)$")  # Freshness indicator policy.
    secret_env: str = Field(default="", pattern=r"^$|^[A-Za-z_][A-Za-z0-9_]*$")
    timeout_seconds: int = Field(default=30, ge=1, le=300)
    max_response_bytes: int = Field(default=1048576, ge=1, le=16777216)
    max_rows: int = Field(default=200, ge=1, le=10000)


class Config(_Record):
    model: ModelSettings
    source: SourceSettings
    bind_host: str = "127.0.0.1"
    port: int = Field(default=8765, ge=1, le=65535)
    knowledge_dir: str = "../var/knowledge"
    artifact_dir: str = "../var/query-artifacts"
    retention_seconds: int = Field(default=86400, ge=1)
    universal_sparql_skill: bool = True


_OVERRIDES = {"MODEL_URL": ("model", "base_url"), "MODEL_NAME": ("model", "name"),
              "MODEL_SECRET_ENV": ("model", "secret_env"), "SPARQL_URL": ("source", "endpoint"),
              "SPARQL_PROXY": ("source", "proxy"),
              "SPARQL_SECRET_ENV": ("source", "secret_env"), "SOURCE_ID": ("source", "id"),
              "SOURCE_VIEW": ("source", "view"), "SOURCE_REVISION": ("source", "revision"),
              "MAPPINGS": ("source", "mappings"), "BIND_HOST": ("bind_host",), "PORT": ("port",),
              "KNOWLEDGE_DIR": ("knowledge_dir",), "ARTIFACT_DIR": ("artifact_dir",),
              "RETENTION_SECONDS": ("retention_seconds",), "SPARQL_SKILL": ("universal_sparql_skill",)}


def _secret(reference):
    if not reference:
        return ""
    value = os.environ.get(reference, "")
    if not value or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ConfigError("Configuration error: required secret environment variable missing/invalid")
    return value


def load_config(profile):
    path = Path(profile)
    if path.suffix != ".toml":
        if path.name != str(profile) or not path.name:
            raise ConfigError("Configuration error: unknown profile")
        path = Path("profiles") / (path.name + ".toml")
    if not path.is_file():
        raise ConfigError("Configuration error: unknown profile")
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        for suffix, keys in _OVERRIDES.items():
            value = os.environ.get("ARIADNE_" + suffix)
            if value is None:
                continue
            if suffix in ("PORT", "RETENTION_SECONDS", "SPARQL_SKILL"):
                value = tomllib.loads("value=" + value)["value"]
            target = data.setdefault(keys[0], {}) if len(keys) == 2 else data
            target[keys[-1]] = value
        config = Config.model_validate(data)
        if ipaddress.ip_address(config.bind_host).version != 4:
            raise ValueError("IPv4 listener required")
        validate_url(config.model.base_url)
        validate_url(config.source.endpoint)
        if config.source.proxy:
            validate_proxy(config.source.proxy)
        if config.source.default_graph is not None:
            _iri(config.source.default_graph)
        for graph in config.source.graphs or ():
            _iri(graph)
        paths = {name: str((path.parent / getattr(config, name)).resolve())
                 for name in ("knowledge_dir", "artifact_dir")}
        knowledge, artifacts = map(Path, paths.values())
        if knowledge.is_relative_to(artifacts) or artifacts.is_relative_to(knowledge):
            raise ValueError("Persistent and ephemeral directories overlap")
        mappings = config.source.mappings
        if mappings:
            mappings = str((path.parent / mappings).resolve())
        for resource in (path.resolve(), Path(mappings) if mappings else None):
            if resource and (resource.is_relative_to(knowledge) or resource.is_relative_to(artifacts)):
                raise ValueError("Configuration/resources must be outside writable data directories")
        secrets = [_secret(config.model.secret_env), _secret(config.source.secret_env)]
        if _contains_secret(config.model_dump(mode="json"), secrets):
            raise ValueError("Secret embedded in configuration")
        return config.model_copy(update={**paths, "source": config.source.model_copy(update={"mappings": mappings})})
    except ConfigError:
        raise
    except (ValueError, OSError, TypeError, KeyError, AttributeError):
        raise ConfigError("Configuration error: unknown profile, invalid settings, URL, or storage separation") from None


def make_source(config):
    """The configured HTTP source. With ``source.graphs``, constructing it measures one COUNT per graph."""
    model, source = config.model, config.source
    secrets = (_secret(model.secret_env), _secret(source.secret_env))
    try:
        return HttpSource(SourceView(source=source.id, view=source.view), source.endpoint,
                          revision=source.revision, inference=source.inference, default_graph=source.default_graph,
                          api_key=secrets[1], protected_secrets=secrets, timeout=source.timeout_seconds,
                          max_rows=source.max_rows, max_bytes=source.max_response_bytes, proxy=source.proxy,
                          graphs=sorted(set(source.graphs)) if source.graphs else None, timeout_hint=source.timeout_hint,
                          indicators=source.indicators)
    except SparqlError as error:
        raise ConfigError(f"Graph-scoped source: freshness indicators unavailable ({error})") from None


def make_runtime(config):
    model, source = config.model, config.source
    secrets = (_secret(model.secret_env), _secret(source.secret_env))
    provider = OpenAICompatibleProvider(model.base_url, model.name, api_key=secrets[0], protected_secrets=secrets,
                                        timeout=model.timeout_seconds, max_bytes=model.max_response_bytes,
                                        max_tokens=model.max_tokens)
    executor = make_source(config)
    try:
        runtime = AskRuntime(executor, provider, source.mappings, Path(config.artifact_dir),
                          knowledge_path=Path(config.knowledge_dir) / "knowledge.sqlite",
                          retention_seconds=config.retention_seconds, include_sparql_skill=config.universal_sparql_skill,
                          recon_limits=ReconLimits(max_probes=0))
        if _contains_secret(runtime.profile, secrets):
            raise ValueError("Secret in configured mappings")
        return runtime
    except (ValueError, OSError, KeyError, TypeError):
        raise ConfigError("Source/profile mismatch or invalid curated mappings/resource") from None


def _writable(config):
    for directory in (config.knowledge_dir, config.artifact_dir):
        path = Path(directory)
        path.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=path) as handle:
            handle.write(b"Ariadne write check")
            handle.flush()
            os.fsync(handle.fileno())
    store = EvidenceStore(Path(config.knowledge_dir) / "knowledge.sqlite")
    try:
        store._db.execute("BEGIN IMMEDIATE")
        store._db.rollback()
    finally:
        store.close()


def preflight(profile):
    checks = []
    def add(name, status, message):
        checks.append({"check": name, "status": status, "message": message})
    try:
        config = load_config(profile)
        add("configuration", "passed", "TOML and environment overrides valid")
        runtime = make_runtime(config.model_copy(update={"universal_sparql_skill": False}))
        add("source_profile", "passed", "Configured source/view and mappings agree")
    except ConfigError as error:
        add("configuration" if not checks else "source_profile", "failed", str(error))
        return {"ok": False, "checks": checks}
    try:
        runtime.provider.propose(({"role": "user", "content": "Reply briefly with READY. This is a connectivity check."},))
        add("model_reachability", "passed", "Model replied")
        add("model_contract", "passed", "Bounded OpenAI-compatible message content received")
    except ModelError as error:
        unreachable = error.category == "model_unreachable"
        add("model_reachability", "failed" if unreachable else "passed", "Endpoint unreachable" if unreachable else "HTTP endpoint reached")
        add("model_contract", "skipped" if unreachable else "failed", str(error))
    store = EvidenceStore(":memory:")  # Diagnostic only; never activated as learned evidence.
    try:
        question = "Connectivity check only"
        origin = Origin(basis="stated", span=(0, len(question)))
        intent = Intent(version="0.1", question=question, view=runtime.source.view, signatures=(),
                        answer=Boolean(origin=origin, where=Compare(origin=origin, operator="eq",
                                       left=Literal(value=False), right=Literal(value=True))))
        scope = runtime.source.authorized_scope  # A graph-scoped source admits only plans within its graphs.
        plan = GroundedPlan(intent=intent, relations=(), entities=(), basis="Constant-false diagnostic; no semantic qualification",
                            graph_scope=scope if scope.mode == "named_set" else None)
        answer = runtime.source.execute(runtime.source.prepare(plan), store)
        if answer.values is not False:
            raise ValueError("Unexpected constant-false probe result")
        add("sparql_reachability", "passed", "SPARQL endpoint replied")
        add("sparql_probe", "passed", "Read-only constant-false ASK validated; not semantic qualification")
    except (ValueError, OSError) as error:
        unreachable = isinstance(error, SparqlError) and error.category == "sparql_unreachable"
        add("sparql_reachability", "failed" if unreachable else "passed", "Endpoint unreachable" if unreachable else "HTTP endpoint reached")
        add("sparql_probe", "skipped" if unreachable else "failed", "SPARQL endpoint unreachable" if unreachable else "SPARQL probe/protocol validation failed")
    finally:
        store.close()
    try:
        _writable(config)
        add("filesystem", "passed", "Separated data directories and SQLite writable")
    except (OSError, ValueError, sqlite3.Error):
        add("filesystem", "failed", "Filesystem permission/write failure")
    try:
        skill = files("ariadne").joinpath("resources/universal_sparql.md").read_text(encoding="utf-8")
        if not skill.strip() or len(skill.encode()) > 12000:
            raise ValueError()
        add("packaged_resource", "passed", "Universal SPARQL skill loaded within bound")
    except (OSError, ValueError):
        add("packaged_resource", "failed", "Packaged universal skill missing/invalid")
    return {"ok": all(check["status"] == "passed" for check in checks), "checks": checks}


def serve(profile):
    from .web import make_server
    config = load_config(profile)
    runtime = make_runtime(config)
    try:
        _writable(config)
    except (OSError, ValueError, sqlite3.Error):
        raise ConfigError("Filesystem permission/write failure") from None
    server = make_server(runtime, host=config.bind_host, port=config.port)
    print(f"Ariadne: http://{config.bind_host}:{config.port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
