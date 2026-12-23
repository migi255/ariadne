# Deploy Ariadne

Python 3.11+ and already-running model/SPARQL services are required. Ariadne neither starts nor changes them. Stage 5 adds collaborative Documents/retrieval with the same configuration and storage mounts; scientific GlyCosmos qualification remains pending. See [Documents and trusted controls](STAGE_5.md).

The [researcher UI/retention milestone](RESEARCHER_UI.md) uses the same host configuration. New contributions expire after 23 hours 55 minutes unless explicitly retained through the local operator CLI; overdue cleanup runs on startup and every 30 seconds while serving. Legacy resources without retention metadata use their original creation deadline and can be removed at startup. Review does not retain text. Deleted supporting documents make dependent mappings/discoveries ineligible. Read the retention report before upgrading a project with existing material; no additional service, mount or browser dependency is required.

## Native startup

From `ariadne/`:

```sh
python3 -m venv .venv
.venv/bin/pip install -e .
cp profiles/deployment.example.toml profiles/deployment.local.toml
# Edit this local TOML with URLs reachable from this host and the served model name.
.venv/bin/ariadne check --profile deployment.local
.venv/bin/ariadne serve --profile deployment.local
```

A full TOML path also works. `python -m ariadne check|serve --profile PATH` is equivalent. Names resolve to `./profiles/<name>.toml`; there is no inheritance or plugin discovery. The UI defaults to `http://127.0.0.1:8765`. Bind addresses are IPv4; changing the bind address is explicit. The UI accepts localhost/configured IP Host headers and matching browser Origins; wildcard binds also accept literal IPv4 hosts. A proxy must preserve a permitted Host and matching Origin. The UI has no built-in multi-user authentication: keep publication on loopback unless access is controlled by your deployment.

The [example TOML](../profiles/deployment.example.toml) defines model, source, limits, UI and storage. Model base URL is the compatible API root (usually ending `/v1`); Ariadne appends `/chat/completions`. SPARQL uses the exact configured URL, including its canonical trailing slash, with read-only URL-encoded POST and SPARQL JSON responses. Redirects, proxy-environment routing and automatic fallback are disabled. If the SPARQL endpoint is reachable only through a local forward proxy, set `source.proxy = "http://host:port"` (or `ARIADNE_SPARQL_PROXY`): only SPARQL requests use it (HTTPS via `CONNECT`), the model connection never does, and `HTTP(S)_PROXY`/`NO_PROXY` remain ignored. Plain HTTP proxies only; no proxy credentials. The proxy is a transport route, not part of the source identity. Source/view IDs bind plans; optional revision/inference metadata is an administrator assertion, not proof of a remote snapshot. `default_graph`, if set, is a fixed protocol dataset parameter. `source.graphs = [...]` (configuration file only; no environment override) is the operator-authorized named-graph list for [remote Findings](REMOTE_FINDINGS_PROPOSAL.md): every plan must then carry an enumerated graph scope within it (plans without one, including legacy Ask mappings, are refused), the list is part of the source identity, and constructing the source issues one COUNT per graph as a change indicator. Leave it unset for the unchanged, unqualified behaviour. [SPARQL protocol](https://www.w3.org/TR/sparql11-protocol/), [result JSON](https://www.w3.org/TR/sparql11-results-json/).

Switch services by editing TOML or exporting `ARIADNE_MODEL_URL`, `ARIADNE_MODEL_NAME`, `ARIADNE_SPARQL_URL`, `ARIADNE_SOURCE_ID` and optionally `ARIADNE_SOURCE_VIEW` / `ARIADNE_SOURCE_REVISION`, then restart. URL changes never rewrite source-specific mappings. Optional `source.mappings` points to the existing reviewed JSON format and must match the configured source/view. Without it Ariadne has no semantic mappings: unsupported questions need input, rather than inventing a KG schema. No GlyCosmos or Wikidata vocabulary is embedded in deployment code.

Other overrides: `ARIADNE_BIND_HOST`, `ARIADNE_PORT`, `ARIADNE_KNOWLEDGE_DIR`, `ARIADNE_ARTIFACT_DIR`, `ARIADNE_RETENTION_SECONDS`, `ARIADNE_MAPPINGS`, `ARIADNE_SPARQL_SKILL=true|false`. Timeouts and response/token/row limits live in TOML. Relative paths resolve from the TOML directory. Persistent and ephemeral directories must not overlap; config/mappings must be outside both writable trees.

For authentication, set `model.secret_env` / `source.secret_env` to an environment-variable name and provide its non-empty value separately. Both HTTP boundaries support Bearer authentication. Never put credentials in TOML or URLs. Native startup does not automatically read dotenv files; use your existing process environment, or load a private `.env.local` shell file before launching. Keep it mode `0600`. Recognized secrets and response echoes are rejected before artifact retention; diagnostics omit headers, bodies and exception details that could disclose them.

## Optional container on the target Docker host

The supplied host-specific model name/URLs are in ignored `profiles/host.local.toml`, not Ariadne core or committed profiles. An ignored `.env.local` contains only example network placeholders. For a checkout without these local files, copy the examples and supply your host values. The operator has reported a successful GPT-OSS/GlyCosmos host deployment and preflight; see [deployment results](DEPLOYMENT_RESULTS.md). Connectivity is **not independently verified from this workspace**; run preflight on your target host.

Find the existing model/SPARQL containers and networks on that host using read-only commands:

```sh
docker ps --format '{{.ID}} {{.Names}}'
# Substitute the actual container IDs/names, which can differ from service DNS aliases:
docker inspect --format '{{json .NetworkSettings.Networks}}' MODEL_CONTAINER SPARQL_CONTAINER
```

Inspect only network information; avoid dumping container environments containing credentials. Verify each existing network's service aliases include the names used in your local profile. Set `ARIADNE_BACKEND_NETWORK` in `.env.local` to their shared existing network. If they use different networks, set it to the model network, also set `ARIADNE_SPARQL_NETWORK`, and add `-f compose.split-networks.yaml` to each Compose command below. Neither file creates those networks or reconnects existing services; Ariadne alone joins the selected external networks when you explicitly deploy it.

```sh
cp .env.example .env.local             # Only if not already present; edit local values.
mkdir -p var/knowledge var/query-artifacts
sudo chown 10001:10001 var/knowledge var/query-artifacts  # Ariadne-owned dirs only.
chmod 750 var/knowledge var/query-artifacts
# Shared-network topology:
docker compose --env-file .env.local -f compose.yaml build
docker compose --env-file .env.local -f compose.yaml run --rm --no-deps ariadne \
  ariadne check --profile /config/host.local.toml
docker compose --env-file .env.local -f compose.yaml up -d --no-deps ariadne
```

When **all backend networks have Docker `internal=true`**, a non-internal network may be required for host port publication. On the first real host deployment, Docker retained `HostConfig.PortBindings` but returned `{"8765/tcp": null}` in `NetworkSettings.Ports`, despite Ariadne listening successfully inside its container. Adding a normal bridge network restored host access. A declared Compose port binding alone is therefore insufficient verification.

Use optional [compose.ui-network.yaml](../compose.ui-network.yaml) to join an existing **non-internal** UI bridge. Set `ARIADNE_UI_NETWORK` in `.env.local` to its name. If no suitable bridge exists, an administrator can explicitly create only the new UI network with `docker network create --driver bridge ariadne-ui`. Check network properties with `docker network inspect --format '{{.Name}} internal={{.Internal}}' NETWORK_NAME`. Do not change the existing internal backend networks or attach their services to the UI network.

Add `-f compose.ui-network.yaml` to each Compose command, alongside the split-network override when needed. For example, the three-network topology starts with:

```sh
docker compose --env-file .env.local -f compose.yaml \
  -f compose.split-networks.yaml -f compose.ui-network.yaml up -d --no-deps ariadne
# Substitute the Ariadne container ID/name from docker ps; verify actual publication:
docker inspect --format '{{json .NetworkSettings.Ports}}' ARIADNE_CONTAINER
docker port ARIADNE_CONTAINER 8765/tcp
curl --fail http://127.0.0.1:8765/  # Use your configured host port if different.
```

Only Ariadne joins the UI bridge. Browser/host traffic reaches its loopback-published UI through that bridge; Ariadne reaches the model and SPARQL service through the unchanged private backend networks. The optional bridge does not widen the host bind address or publish backend ports. It may provide Ariadne with an outbound route; no egress isolation is claimed.

The container is non-root (`10001:10001`), has a read-only root filesystem/config mount, drops all Linux capabilities, sets `no-new-privileges`, and limits CPU/RAM/PIDs to 2 CPUs / 1 GiB / 128. Only the two data mounts are writable. Configuration and any supplied mappings are read-only; registered text resources and retrieval provenance use the existing knowledge SQLite mount. No model or SPARQL ports are published or rebound. Container UI listens on `0.0.0.0:8765` for Docker publication; the **host** UI port defaults to `127.0.0.1:8765`.

Network relationship: **browser → Ariadne UI; Ariadne → model; Ariadne → SPARQL**. The model needs neither filesystem nor SPARQL access. Joining an existing network grants reachability, not outbound isolation; this Compose configuration enforces **no egress isolation**. Native Ariadne can use services already reachable from the host; Docker-internal DNS names normally require the container topology, not new service publications.

## Preflight, files and restart

`ariadne check --profile NAME` independently checks configuration/source mappings, one bounded model response, one compiled constant-false ASK, writable directories/SQLite, and packaged skill loading. JSON reports distinguish unreachable endpoints, response/probe protocol failures, source/profile mismatch, configuration and filesystem errors. Failures exit nonzero; other endpoint/filesystem/resource checks continue when configuration is usable. It creates/checks storage but retains no scientific discovery. Connectivity does **not** qualify general compiler shapes, populated mappings, endpoint cost protection or remote revision semantics. Remote Explore remains disabled; client timeouts and LIMIT alone are insufficient server-cost protection.

```text
var/knowledge/knowledge.sqlite     persistent resources/retrievals/operational-model/evidence storage
var/query-artifacts/<run-id>/      exact question/intent/SPARQL/raw result/result/answer/receipt
profiles/*.local.toml, .env.local  host configuration, kept outside commits/build context
```

Ask downloads expire after 24 hours by default and are refused afterwards. The in-process maintenance loop deletes Ask directories only when their document context expired; other expired Ask directories are not swept automatically. Remove those only when no run is active; never sweep `knowledge/`. Finish active work before Ctrl-C or `docker compose ... stop ariadne`. Restart uses the same mounts and does not replay requests. Forced termination may leave an incomplete run/receipt; committed evidence survives, but Ariadne does not promise cancellation of an endpoint query already dispatched. No automatic restart crawler or learning task exists.
