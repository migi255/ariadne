"""Small project-shared Documents/Explore/Ask surface; no individual authentication."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import ipaddress
from urllib.parse import urlsplit
from threading import Event, Lock, Thread
from importlib.resources import files
import logging
import sqlite3
from uuid import uuid4
from . import documents


_PAGE = files("ariadne").joinpath("resources/researcher.html").read_text(encoding="utf-8")


def make_server(runtime, *, host="127.0.0.1", port=8765, cleanup_interval=30):
    if not 0 < cleanup_interval <= 30:
        raise ValueError("Cleanup interval must be positive and at most 30 seconds")
    runs = {}
    state_lock = Lock()
    run_lock = Lock()
    runtime.cleanup_documents()  # Overdue documents are removed before serving any request.

    def cleanup_once():
        affected = runtime.cleanup_documents()
        with state_lock:
            for identifier, snapshot in runs.items():
                if snapshot["result"] and (identifier in affected or not runtime._context_live(snapshot["result"].get("configured_context", []))):
                    snapshot.update(state="Expired", result={"status": "context_expired", "run_id": identifier,
                                    "message": "Document context expired. Run artifacts were removed; learned graph evidence is retained."})

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code, body, mime="application/json", download=None):
            if isinstance(body, str):
                body = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", mime + ("; charset=utf-8" if mime.startswith("text/") else ""))
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if download:
                self.send_header("Content-Disposition", f'attachment; filename="{download}"')
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code, value):
            self._send(code, json.dumps(value, ensure_ascii=False).encode("utf-8"))

        def _allowed_request(self):
            try:
                header = self.headers.get("Host", "")
                name = urlsplit("//" + header).hostname
                if name and name not in (host, "127.0.0.1", "localhost"):
                    if host != "0.0.0.0" or ipaddress.ip_address(name).version != 4:
                        return False
                origin = self.headers.get("Origin")
                return not origin or (urlsplit(origin).scheme in ("http", "https") and urlsplit(origin).netloc == header)
            except ValueError:
                return False

        def do_GET(self):
            if not self._allowed_request():
                return self._json(403, {"error": "Host/origin rejected"})
            if self.path == "/":
                return self._send(200, _PAGE, "text/html")
            pieces = self.path.split("/")
            if pieces[:3] == ["", "api", "documents"]:
                store = runtime.document_store()
                try:
                    if len(pieces) == 3:
                        resources = [{**item.model_dump(mode="json", exclude={"content"}),
                                      "eligible": documents.applicable(item, runtime.source.view, runtime.profile_hash, store.now())}
                                     for item in documents.registered(store)
                                     if item.view == runtime.source.view]
                        return self._json(200, {"resources": resources, "view": runtime.source.view.model_dump(),
                                               "profile_sha256": runtime.profile_hash, "identity": "shared-project; attribution is not authentication",
                                               "explore": {"enabled": runtime.limits.max_probes > 0 and runtime.limits.max_rounds > 0,
                                                           "relations": [{"name": name, "description": runtime.profile["relations"][name]["description"]}
                                                                         for name in runtime.candidates]}})
                    if len(pieces) == 4:
                        item = documents.inspect(store, pieces[3])
                        if item.view != runtime.source.view:
                            raise KeyError(pieces[3])
                        data = item.model_dump(mode="json")
                        data["sections"] = [f"chars:{start}:{end}" for start, end in documents.sections(item.content)]
                        return self._json(200, data)
                except documents.ReferenceError as error:
                    return self._json(410, {"error": str(error)})
                except (KeyError, ValueError):
                    return self._json(404, {"error": "Document unavailable"})
                finally:
                    store.close()
            if len(pieces) >= 4 and pieces[:3] == ["", "api", "runs"]:
                run_id = pieces[3]
                with state_lock:
                    snapshot = dict(runs[run_id]) if run_id in runs else None
                if snapshot is None:
                    return self._json(404, {"error": "Unknown run"})
                if len(pieces) == 4:
                    if snapshot["result"]:
                        snapshot["result"] = runtime.public_result(snapshot["result"])
                        if snapshot["result"]["status"] == "context_expired":
                            snapshot["state"] = "Expired"
                    return self._json(200, snapshot)
                if len(pieces) == 5 and pieces[4] == "notes":
                    try:
                        return self._send(200, runtime.notes(run_id), "text/plain", "notes.md")
                    except (ValueError, KeyError, OSError):
                        return self._json(404, {"error": "Notes unavailable"})
                if len(pieces) == 6 and pieces[4] == "artifacts" and snapshot["result"] and snapshot["result"]["status"] == "complete":
                    name = pieces[5]
                    try:
                        data = runtime.artifact(run_id, name)
                    except (ValueError, OSError, KeyError):
                        return self._json(404, {"error": "Artifact unavailable or expired"})
                    return self._send(200, data, "text/plain", name)
            return self._json(404, {"error": "Not found"})

        def do_POST(self):
            if not self._allowed_request():
                return self._json(403, {"error": "Host/origin rejected"})
            if self.path.startswith("/api/documents/"):
                return self._json(403, {"error": "Document controls require trusted local operator CLI"})
            if self.path == "/api/documents" and self.headers.get("Content-Type") == "application/json":
                if not run_lock.acquire(blocking=False):
                    return self._json(409, {"error": "A run is active"})
                store = None
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 < length <= 100000:
                        raise ValueError("Import limit")
                    item = documents.Contribution.model_validate_json(self.rfile.read(length))
                    if item.view != runtime.source.view or item.profile_sha256 not in (None, runtime.profile_hash):
                        raise ValueError("Source/profile mismatch")
                    store = runtime.document_store()
                    runtime.cleanup_documents()
                    resource = documents.register(store, item)
                    return self._json(201, resource.model_dump(mode="json"))
                except (ValueError, TypeError, UnicodeError) as error:
                    message = str(error) if ("storage limit" in str(error) or str(error) == "Text import exceeds 65536 bytes") else "Invalid text contribution or source/profile applicability"
                    return self._json(400, {"error": message})
                finally:
                    if store is not None:
                        store.close()
                    run_lock.release()
            if self.path not in ("/api/ask", "/api/explore") or self.headers.get("Content-Type") != "application/json":
                return self._json(404, {"error": "Not found"})
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 4096:
                    raise ValueError()
                body = json.loads(self.rfile.read(length))
                explore = self.path == "/api/explore"
                required = {"relations"} if explore else {"question"}
                if type(body) is not dict or not required <= set(body) or set(body) - required - {"document_references"}:
                    raise ValueError()
                raw_references = body.get("document_references", [])
                if type(raw_references) is not list or len(raw_references) > 4:
                    raise documents.ReferenceError("Attach at most four documents using immutable IDs, digests and versions.")
                try:
                    references = tuple(documents.Reference.model_validate(item) for item in raw_references)
                except ValueError:
                    raise documents.ReferenceError("Each document reference requires an immutable resource_id, matching digest and version 1; titles are not identifiers.") from None
                if references:
                    runtime.validate_references(references)
                if explore:
                    names = body["relations"]
                    if (type(names) is not list or not names or any(type(n) is not str or n not in runtime.candidates for n in names)
                            or len(set(names)) != len(names)):
                        raise ValueError()
                else:
                    question = body["question"]
                    if type(question) is not str or not question.strip() or len(question) > 500:
                        raise ValueError()
            except documents.ReferenceError as error:
                return self._json(400, {"error": str(error)})
            except (ValueError, UnicodeError, TypeError):
                return self._json(400, {"error": "Invalid question request"})
            if not run_lock.acquire(blocking=False):
                return self._json(409, {"error": "A run is active"})
            run_id = uuid4().hex
            with state_lock:
                runs[run_id] = {"state": "Investigating" if explore else "Interpreting", "result": None}

            def worker():
                def update(value):
                    with state_lock:
                        runs[run_id]["state"] = value
                try:
                    result = (runtime.explore(tuple(names), on_state=update, run_id=run_id, document_references=references) if explore
                              else runtime.ask(question, on_state=update, run_id=run_id, document_references=references))
                except Exception as error:
                    from .http_source import SparqlError
                    result = {"status": "execution_error", "message": "Run execution failed", "run_id": run_id}
                    if isinstance(error, SparqlError):
                        result.update(status=error.category, message=str(error))
                    elif isinstance(error, documents.ReferenceError):
                        result.update(status="invalid_reference", message=str(error))
                    update("Failed")
                finally:
                    with state_lock:
                        runs[run_id]["result"] = runtime.public_result(result)
                    run_lock.release()

            Thread(target=worker, daemon=True).start()
            return self._json(202, {"run_id": run_id})

        def log_message(self, format, *args):
            pass

    class ManagedServer(ThreadingHTTPServer):
        def serve_forever(self, poll_interval=0.5):
            self._cleanup_stop = Event()
            def maintain():
                while not self._cleanup_stop.wait(cleanup_interval):
                    try:
                        cleanup_once()
                    except (OSError, ValueError, sqlite3.Error):
                        logging.getLogger(__name__).error("Document cleanup failed; expired content remains inaccessible. Retrying.")
            worker = Thread(target=maintain, daemon=True)
            worker.start()
            try:
                return super().serve_forever(poll_interval)
            finally:
                self._cleanup_stop.set()
                worker.join(timeout=2)

    server = ManagedServer((host, port), Handler)
    server.cleanup_once = cleanup_once
    server.daemon_threads = True
    return server


def main():
    """Run the minimal Ask UI against an explicitly selected local RDF fixture."""
    import argparse
    import os
    from pathlib import Path

    from rdflib import Graph

    from .ask import AskRuntime
    from .ir import SourceView
    from .provider import OpenAICompatibleProvider
    from .sparql import LocalSource, parse_local

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph", type=Path, required=True, help="Local N-Triples file")
    parser.add_argument("--profile", type=Path, required=True, help="Curated profile JSON")
    parser.add_argument("--knowledge", type=Path, help="Persistent knowledge SQLite path outside artifacts")
    parser.add_argument("--artifacts", type=Path, required=True, help="Ask artifact directory")
    parser.add_argument("--model-url", required=True, help="OpenAI-compatible base URL ending in /v1")
    parser.add_argument("--model", required=True)
    parser.add_argument("--model-key-env", default="ARIADNE_MODEL_KEY")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--retention-hours", type=int, default=24)
    args = parser.parse_args()
    profile = json.loads(args.profile.read_text(encoding="utf-8"))
    view = SourceView.model_validate(profile["view"])
    graph = parse_local(Graph(), args.graph, "nt")
    source = LocalSource(view, graph)
    provider = OpenAICompatibleProvider(args.model_url, args.model,
                                        api_key=os.environ.get(args.model_key_env, ""))
    runtime = AskRuntime(source, provider, args.profile, args.artifacts,
                         retention_seconds=args.retention_hours * 3600, knowledge_path=args.knowledge)
    server = make_server(runtime, port=args.port)
    print(f"Ariadne Ask: http://127.0.0.1:{server.server_port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
