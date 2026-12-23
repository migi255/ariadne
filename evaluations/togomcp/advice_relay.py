"""Attach Ariadne's query-time advice to an MCP server's normal SPARQL tool responses (thin consumer integration).

    advice_relay.py PACKAGE.json LOG.jsonl -- COMMAND [ARGS...]

Runs COMMAND (a stdio MCP server, here TogoMCP's launcher) as a child and relays both directions unchanged, with one
exception: for each `run_sparql` call, once the server has answered, `ariadne.advice.advise` reads the same query
against the frozen package. Only when it returns advice is a clearly marked advisory block appended after the
server's result (as an extra content item and after the structured result text). The query, its validation,
authorization, execution and result are never changed or repeated. Every run_sparql call is logged with the advice
kinds and Findings attached (if any), the characters appended and the advice latency.
"""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from ariadne.advice import advise  # noqa: E402

HEADER = ("--- Ariadne advisory (structural evidence from a frozen knowledge package; it did not change, run or authorize "
          "this query, and it states no scientific meaning) ---")


def advisory(result):
    lines = [HEADER] + [f"- [{a['kind']}] {a['text']} (Finding {a['finding']})" for a in result["advice"]]
    if result["truncated"]:
        lines.append(f"- {result['truncated']} further items omitted.")
    return "\n".join(lines)


def main(package_path, log_path, command):
    package = json.loads(Path(package_path).read_text(encoding="utf-8"))
    child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
    pending, lock = {}, threading.Lock()

    def inbound():  # Client -> server, unchanged; remember run_sparql queries by request id.
        for line in sys.stdin:
            try:
                message = json.loads(line)
                params = message.get("params") or {}
                if message.get("method") == "tools/call" and params.get("name") == "run_sparql" and "id" in message:
                    args = params.get("arguments") or {}
                    with lock:
                        pending[message["id"]] = str(args.get("sparql_query", args.get("query", "")))
            except ValueError:
                pass
            child.stdin.write(line)
            child.stdin.flush()
        child.stdin.close()

    threading.Thread(target=inbound, daemon=True).start()
    for line in child.stdout:  # Server -> client; append advice only to answered run_sparql calls.
        try:
            message = json.loads(line)
        except ValueError:
            sys.stdout.write(line)
            sys.stdout.flush()
            continue
        with lock:
            query = pending.pop(message.get("id"), None) if "id" in message else None
        result = message.get("result")
        if query is not None and isinstance(result, dict):
            started = time.monotonic()
            record = {"time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "id": message["id"],
                      "query_sha256": hashlib.sha256(query.encode()).hexdigest()}
            try:
                answer = advise(package, query)
                record.update(advice=[[a["kind"], a["finding"]] for a in answer["advice"]], omitted=answer["omitted"])
                if answer["advice"]:
                    block = advisory(answer)
                    result.setdefault("content", []).append({"type": "text", "text": block})
                    structured = result.get("structuredContent")
                    if isinstance(structured, dict) and isinstance(structured.get("result"), str):
                        structured["result"] += "\n\n" + block
                    record["chars"] = len(block)
                    line = json.dumps(message, ensure_ascii=False) + "\n"
            except Exception as error:  # An unparsable query gets no advice, never a guess.
                record["error"] = f"{type(error).__name__}: {error}"[:300]
            record["advice_ms"] = round((time.monotonic() - started) * 1000, 1)
            with open(log_path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(record) + "\n")
        sys.stdout.write(line)
        sys.stdout.flush()
    child.wait()


if __name__ == "__main__":
    if len(sys.argv) < 5 or sys.argv[3] != "--":
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2], sys.argv[4:])
