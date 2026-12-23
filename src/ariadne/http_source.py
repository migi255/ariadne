"""Configured read-only HTTP transport beneath the existing SPARQL admission boundary."""

import hashlib
import json
import time

from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from .ir import GraphScope
from .provider import _NoRedirect
from .sparql import LocalSource, _hash, _iri, _json

_XSD_INTEGER = "http://www.w3.org/2001/XMLSchema#integer"


class SparqlError(ValueError):
    def __init__(self, message, *, category="sparql_probe"):
        super().__init__(message)
        self.category = category


def validate_url(url):
    if type(url) is not str or any(ord(c) <= 32 or ord(c) == 127 for c in url):
        raise ValueError("Invalid endpoint URL")
    parts = urlsplit(url)
    if (parts.scheme not in ("http", "https") or not parts.hostname or parts.username
            or parts.password or parts.query or parts.fragment):
        raise ValueError("Endpoint must be HTTP(S), without credentials, query or fragment")
    parts.port  # Reject malformed ports before dispatch.
    return url


def validate_proxy(url):
    """Explicit plain-HTTP forward proxy (http://host:port); returns host:port for this source only."""
    validate_url(url)
    parts = urlsplit(url)
    if parts.scheme != "http" or parts.port is None or parts.path not in ("", "/"):
        raise ValueError("SPARQL proxy must be http://host:port")
    return parts.netloc


def _contains_secret(value, secrets):
    if isinstance(value, str):
        return any(secret and secret in value for secret in secrets)
    if isinstance(value, dict):
        return any(_contains_secret(k, secrets) or _contains_secret(v, secrets) for k, v in value.items())
    return isinstance(value, list) and any(_contains_secret(v, secrets) for v in value)


class HttpSource(LocalSource):
    """Reuse compiler, issuance, single-use admission and result checks; replace only acquisition.

    The retained source is a configuration descriptor, not a remote dataset snapshot.
    Without ``graphs`` no graph-scoped plan is admitted and no receipt is reusable evidence.
    With an operator-configured ``graphs`` list (never from a model, question or query), that
    list is the authorized ``named_set``: every plan must carry an enumerated scope within it,
    the list is part of the source identity, and one bounded COUNT per graph, measured at
    construction, gives weak change indicators. Remote Explore stays unqualified.
    """

    def __init__(self, view, endpoint, *, revision=None, inference=None, default_graph=None,
                 api_key="", timeout=30, max_rows=200, max_bytes=1048576, protected_secrets=(), proxy=None,
                 graphs=None, timeout_hint=False, indicators="count"):
        self.view = view.model_copy()
        self.endpoint = validate_url(endpoint)
        # Transport route only, not source identity; applied per request, never from proxy environment.
        self._proxy = validate_proxy(proxy) if proxy else None
        if timeout <= 0 or type(max_rows) is not int or max_rows < 1 or type(max_bytes) is not int or max_bytes < 1:
            raise ValueError("Positive HTTP timeout and response limits required")
        if default_graph is not None:
            _iri(default_graph)
        self.source_revision, self.inference, self.default_graph = revision, inference, default_graph
        self._authorized = GraphScope(mode="named_set", graphs=tuple(graphs)) if graphs is not None else None
        self.api_key = self._bound_key = api_key
        self._protected_secrets = (api_key, *protected_secrets)
        self.timeout, self.max_rows, self.max_bytes = timeout, max_rows, max_bytes
        self.query_count, self._issued = 0, {}
        # Opt-in: ask the endpoint to stop at the same limit (Virtuoso's `timeout` parameter, in milliseconds) so a
        # query the client abandons does not keep running. Its partial "anytime" answers are rejected below.
        self._timeout_hint = bool(timeout_hint)
        if indicators not in ("count", "sample-digest", "none"):
            raise ValueError("Indicator policy must be count, sample-digest or none")
        self._indicator_policy = indicators
        self.metrics = []  # One record per HTTP request: what, how long, how large, and whether it failed.
        self._opener = build_opener(ProxyHandler({}), _NoRedirect())
        self._snapshot = self._descriptor()
        self._source_hash = _hash(_json(self._snapshot))
        self._indicators = {graph: self._indicator(graph) for graph in self._authorized.graphs} if self._authorized else {}

    def _descriptor(self):
        descriptor = {"kind": "sparql-http", "endpoint": self.endpoint, "view": self.view.model_dump(),
                      "revision": self.source_revision, "revision_basis": "administrator assertion; not verified",
                      "inference": self.inference, "default_graph": self.default_graph,
                      "timeout": self.timeout, "max_rows": self.max_rows, "max_bytes": self.max_bytes}
        if self._authorized:  # Unqualified descriptors, and so their source identities, stay unchanged.
            descriptor["graphs"] = list(self._authorized.graphs)
        return descriptor

    @property
    def revision(self):
        if _hash(_json(self._descriptor())) != self._source_hash or self.api_key != self._bound_key:
            raise ValueError("Configured source changed after construction")
        return self._source_hash

    @property
    def triple_count(self):
        raise ValueError("Remote Explore is unqualified: no endpoint cost protection or snapshot bound")

    @property
    def authorized_scope(self):
        return self._authorized or GraphScope(mode="local")

    @property
    def freshness_indicators(self):
        """Source identity plus per-graph counts: they can show change, never that content is unchanged."""
        if not self._authorized:
            return {}
        return {"@source": self.revision, **self._indicators}

    def _admit_scope(self, plan):
        if not self._authorized:
            super()._admit_scope(plan)  # Unqualified: no graph-scoped plan is admitted.
        elif plan.graph_scope is None or not plan.graph_scope.within(self._authorized):
            raise ValueError("Query scope exceeds the authorized view")

    def _receipt_scope(self, request):
        scope = request.plan.graph_scope
        if scope is None:
            return {}
        indicators = self.freshness_indicators
        return {"scope": {"authorized": self.authorized_scope.model_dump(mode="json"),
                          "query": scope.model_dump(mode="json"),
                          "fingerprints": {key: indicators[key] for key in ("@source", *scope.graphs)}}}

    def _indicator(self, graph):
        """A weak change indicator per the operator's policy; never proof that content is unchanged.

        ``count`` is an exact full-graph aggregate (unbounded cost); ``sample-digest`` hashes the first 32 streamed
        triples (cheap; sees only changes near the start of the engine's order, and an order change reads as a
        change); ``none`` measures nothing, so freshness rests on maximum age and rechecks.
        """
        if self._indicator_policy == "none":
            return "unmeasured"
        if self._indicator_policy == "count":
            return self._count(graph)
        query = f"SELECT ?s ?p ?o WHERE {{ GRAPH {_iri(graph)} {{ ?s ?p ?o }} }} LIMIT 32"
        data = json.loads(self._post(query, 65536, kind="indicator sample digest"))
        try:
            rows = data["results"]["bindings"]
            if not isinstance(rows, list):
                raise TypeError
        except (KeyError, TypeError):
            raise SparqlError("Freshness indicator sample response is malformed") from None
        return "digest:" + hashlib.sha256(_json(rows).encode("utf-8")).hexdigest()[:16]

    def _count(self, graph):
        """One fixed, bounded COUNT of an authorized graph; a change indicator, never evidence."""
        query = f"SELECT (COUNT(*) AS ?n) WHERE {{ GRAPH {_iri(graph)} {{ ?s ?p ?o }} }}"
        data = json.loads(self._post(query, 4096, kind="indicator count"))
        try:
            rows = data["results"]["bindings"]
            cell = rows[0]["n"]
            if (data["head"].get("vars") != ["n"] or len(rows) != 1 or set(rows[0]) != {"n"}
                    or cell.get("type") not in ("literal", "typed-literal") or cell.get("datatype") != _XSD_INTEGER
                    or not cell["value"].isdigit() or str(int(cell["value"])) != cell["value"]):
                raise ValueError
        except (KeyError, IndexError, TypeError, AttributeError, ValueError):
            raise SparqlError("Freshness indicator COUNT response is malformed") from None
        return "count:" + cell["value"]

    def _read(self, request):
        return self._post(request.sparql, request.max_bytes, kind="admitted request", request_id=request.id)

    def _post(self, query, max_bytes, *, kind, request_id=None):
        started, record = time.perf_counter(), {"kind": kind, "request": request_id,
                                             "query_sha256": hashlib.sha256(query.encode("utf-8")).hexdigest()}
        try:
            text = self._exchange(query, max_bytes)
        except SparqlError as error:
            record.update(outcome=error.category, error=str(error))
            raise
        else:
            record.update(outcome="ok", bytes=len(text.encode("utf-8")))
            return text
        finally:
            record["elapsed_ms"] = round((time.perf_counter() - started) * 1000)
            self.metrics.append(record)

    def _exchange(self, query, max_bytes):
        parameters = {"query": query}
        if self._timeout_hint:
            parameters["timeout"] = str(int(self.timeout * 1000))
        if self.default_graph:
            parameters["default-graph-uri"] = self.default_graph
        headers = {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/sparql-results+json",
                   "Accept-Encoding": "identity", "User-Agent": "Ariadne/0.1"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        outgoing = Request(self.endpoint, data=urlencode(parameters).encode("utf-8"), headers=headers, method="POST")
        if self._proxy:
            outgoing.set_proxy(self._proxy, "http")
        try:
            with self._opener.open(outgoing, timeout=self.timeout) as response:
                mime = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
                if (response.status != 200 or mime not in ("application/sparql-results+json", "application/json")
                        or response.headers.get("Content-Encoding", "identity") != "identity"):
                    raise SparqlError("SPARQL HTTP/media-type failure")
                # Virtuoso marks answers that are not complete: a partial "anytime" result at its time limit, or a
                # result cut at its server row cap. Either would read as complete, so neither is accepted.
                if response.headers.get("X-SQL-State"):
                    raise SparqlError("SPARQL endpoint returned a partial result at its time limit", category="sparql_partial")
                if response.headers.get("X-SPARQL-MaxRows"):
                    raise SparqlError("SPARQL endpoint truncated the result at its row cap", category="sparql_truncated")
                raw = response.read(max_bytes + 1)
                if len(raw) > max_bytes:
                    raise SparqlError("SPARQL response byte limit exceeded")
            text = raw.decode("utf-8")
            if _contains_secret(json.loads(text), self._protected_secrets):
                raise SparqlError("SPARQL response contains a configured secret")
            return text
        except HTTPError as error:
            raise SparqlError("SPARQL HTTP failure") from error
        except (URLError, TimeoutError, OSError) as error:
            raise SparqlError("SPARQL endpoint unreachable", category="sparql_unreachable") from error
        except (UnicodeError, json.JSONDecodeError) as error:
            raise SparqlError("SPARQL response is not UTF-8 JSON") from error
