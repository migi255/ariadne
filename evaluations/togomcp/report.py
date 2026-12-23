"""Collect, check and score one finished answering trial (evaluation tooling, stdlib only).

    report.py TRIAL          collect the transcript, check the session's isolation and MIE delivery, summarize the
                             gateway log and extract the final SPARQL and answer
    report.py TRIAL --score  also score the final answer against the frozen private reference

Writes .local-eval/togomcp-runs/trials/TRIAL/report.json and final.txt. Prints only checks and metrics: never the
question, the reference or the condition.
"""

import collections
from datetime import datetime, timezone
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import workspace as w  # noqa: E402



def _text(content):
    if isinstance(content, str):
        return content
    return "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in content or [])


def _mcp_payload(text):
    """The MCP tool result as the server returned it (TogoMCP wraps it as {"result": ...})."""
    try:
        data = json.loads(text)
        return data.get("result", text) if isinstance(data, dict) else text
    except ValueError:
        return text


def isolation(trial, entries):
    """Checks on what the child session actually received, from its own transcript."""
    attachments = [e["attachment"] for e in entries if e.get("type") == "attachment"]
    env = next((a["snapshot"] for a in attachments if a.get("type") == "environment"), {})
    model = next((a["identity"]["modelId"] for a in attachments if a.get("type") == "model"), None)
    blob = json.dumps(attachments)
    users = [e for e in entries if e.get("type") == "user" and not isinstance(e["message"]["content"], list)
             or e.get("type") == "user" and not any(isinstance(p, dict) and p.get("type") == "tool_result"
                                                     for p in e["message"]["content"])]
    first = _text(users[0]["message"]["content"]) if users else ""
    tools = collections.Counter(p["name"] for e in entries if e.get("type") == "assistant"
                                for p in e["message"].get("content") or [] if isinstance(p, dict) and p.get("type") == "tool_use")
    prompt = None if trial in w.AUTHORING else w.trial_prompt(trial)  # Check sessions get an operator prompt.
    norm = lambda s: " ".join(s.split())
    inner = re.sub(r"</?pasted_content[^>]*>", "", first)
    return {
        "model": model, "model_ok": model == "claude-opus-5-5",
        "cwd_ok": env.get("workingDirectory") == str(w.SESSIONS / trial), "git_repo": env.get("isGitRepo"),
        "no_git_status": "gitStatus" not in blob, "no_project_instructions": "CLAUDE.md" not in blob and "claudeMd" not in blob,
        "no_memory": "MEMORY.md" not in blob, "user_messages": len(users),
        "prompt_exact": None if prompt is None else norm(inner) == norm(prompt), "follow_up_messages": max(0, len(users) - 1),
        "tools_used": dict(tools), "only_togomcp_tools": all(name.startswith(("mcp__togomcp__", "mcp__glygen__", "mcp__ariadne__")) for name in tools),
        "tool_results_moved_to_file": sum(1 for e in entries for p in (e.get("message") or {}).get("content") or []
                                          if isinstance(e.get("message", {}).get("content"), list) and isinstance(p, dict)
                                          and p.get("type") == "tool_result"
                                          and re.search(r"tool-results|too large|saved to", _text(p.get("content"))[:2000], re.I)),
    }


def mie_delivery(trial, entries):
    """Whether every get_MIE_file result reached the model inline and contained the frozen variant whole."""
    condition = w.AUTHORING[trial][0] if trial in w.AUTHORING else w.assignment(trial)[0]
    if condition == w.study().get("native"):
        return {"calls": [], "not_applicable": "native MCP server"}
    frozen = _served((w.RUNS / "mie" / condition / w.mie_name()).read_text(encoding="utf-8"))  # As TogoMCP serves it.
    calls = {p["id"]: p.get("input") for e in entries if e.get("type") == "assistant"
             for p in e["message"].get("content") or [] if isinstance(p, dict) and p.get("type") == "tool_use"
             and p["name"].endswith("get_MIE_file")}
    results = []
    for e in entries:
        for p in e.get("message", {}).get("content") or [] if isinstance(e.get("message", {}).get("content"), list) else []:
            if isinstance(p, dict) and p.get("type") == "tool_result" and p.get("tool_use_id") in calls:
                text = _mcp_payload(_text(p.get("content")))
                results.append({"input": calls[p["tool_use_id"]], "chars": len(text),
                                "persisted_to_file": bool(re.search(r"tool-results|too large|saved to", text, re.I)),
                                "frozen_variant_whole": frozen.strip() in text})
    glycosmos = [r for r in results if r["frozen_variant_whole"]]
    return {"calls": results, "glycosmos_delivered_inline": bool(glycosmos) and not any(r["persisted_to_file"] for r in glycosmos)}  # The study's MIE, by its historical key.


ADVISORY = "--- Ariadne advisory ("
_CHECK_KEY = re.compile(r"^(\s*)check:\s*$")


def _served(content):
    """TogoMCP's rendering of an MIE before delivery: every `check:` block (a CI fixture) is removed. A copy of
    togo_mcp.rdf_portal._strip_check_blocks at the pinned commit 847a90a, so delivery is judged against what the
    server sends, not the raw file."""
    out, lines, i = [], content.splitlines(keepends=True), 0
    while i < len(lines):
        m = _CHECK_KEY.match(lines[i])
        if not m:
            out.append(lines[i])
            i += 1
            continue
        indent, i = len(m.group(1)), i + 1
        while i < len(lines) and (not lines[i].strip() or len(lines[i]) - len(lines[i].lstrip()) > indent):
            i += 1
    return "".join(out)


def guidance(entries):
    """How the session consumed guidance, from its own transcript (measured, not estimated).

    Documentation (get_MIE_file, TogoMCP_Usage_Guide) and Ariadne advice calls: characters returned, latency from tool
    call to result, and whether the result was moved to a file. Orientation: seconds from the prompt to the first
    run_sparql call. For each documentation or advice result, the uncached input (input + cache creation) of the
    next model request is a measured upper bound on the tokens that result added: it also holds anything else new
    in that turn. After each advice call, whether the next run_sparql query differs from the advised one.
    """
    stamp = lambda e: datetime.fromisoformat(e["timestamp"].replace("Z", "+00:00")) if e.get("timestamp") else None
    prompt = next((stamp(e) for e in entries if e.get("type") == "user" and isinstance(e["message"]["content"], str)), None)
    calls, results, requests = {}, {}, []
    for e in (e for e in entries if e.get("type") in ("assistant", "user")):  # Request blobs repeat parts, untimed.
        message = e.get("message") or {}
        if e.get("type") == "assistant" and message.get("id"):
            if not requests or requests[-1]["id"] != message["id"]:
                requests.append({"id": message["id"], "at": stamp(e), "usage": message.get("usage") or {}})
            else:
                requests[-1]["usage"] = message.get("usage") or requests[-1]["usage"]
        for part in message.get("content") or [] if isinstance(message.get("content"), list) else []:
            if isinstance(part, dict) and part.get("type") == "tool_use":
                calls[part["id"]] = (part["name"], part.get("input") or {}, stamp(e))
            if isinstance(part, dict) and part.get("type") == "tool_result":
                results[part["tool_use_id"]] = (stamp(e), _text(part.get("content")))
    def next_request(after):
        return next((r for r in requests if r["at"] and after and r["at"] > after), None)
    ordered = sorted(((t, n, a, i) for i, (n, a, t) in calls.items()), key=lambda x: x[0] or datetime.min.replace(tzinfo=timezone.utc))
    sparql = [(t, a) for t, n, a, _ in ordered if n.endswith("__run_sparql")]
    record = {"orientation_s": round((sparql[0][0] - prompt).total_seconds(), 1) if sparql and prompt else None,
              "documentation": [], "advice": [], "attached_advice": []}
    for t, name, args, ident in ordered:
        attached = name.endswith("__run_sparql") and ident in results and ADVISORY in results[ident][1]
        kind = ("documentation" if name.endswith(("__get_MIE_file", "__TogoMCP_Usage_Guide")) else "advice"
                if name.startswith("mcp__ariadne__") else "attached_advice" if attached else None)
        if not kind or ident not in results:
            continue
        done, text = results[ident]
        if kind == "attached_advice":  # Only the appended advisory block, not the query result before it.
            text = text[text.index(ADVISORY):]
        following = next_request(done)
        item = {"tool": name.split("__")[-1], "chars": len(text), "latency_s": round((done - t).total_seconds(), 2) if done and t else None,
                "moved_to_file": bool(re.search(r"tool-results|too large|saved to", text[:2000], re.I)),
                "next_request_new_input_tokens": (following["usage"].get("input_tokens", 0) + following["usage"].get("cache_creation_input_tokens", 0)) if following else None}
        if name.endswith(("__ariadne_advise_sparql", "__run_sparql")):
            later = next((a for st, a in sparql if st and t and st > t), None)
            norm = lambda q: " ".join(str(q).split())
            item["next_query_changed"] = None if later is None else norm(later.get("sparql_query", later.get("query", ""))) != norm(args.get("sparql_query", ""))
            try:
                item["advice_kinds"] = ([a["kind"] for a in json.loads(text).get("advice", [])] if kind == "advice"
                                        else re.findall(r"- \[([a-z_]+)\] ", text))  # Also inside escaped JSON text.
            except ValueError:
                item["advice_kinds"] = None
        record[kind].append(item)
    for kind in ("documentation", "advice", "attached_advice"):
        record[kind + "_chars"] = sum(i["chars"] for i in record[kind])
    return record


def gateway(trial):
    log = w.RUNS / "trials" / trial / "gateway.jsonl"  # Absent when the session never sent a query.
    rows = [json.loads(line) for line in open(log)] if log.exists() else []
    forwarded = [r for r in rows if r.get("decision") == "forwarded"]
    refused = collections.Counter(re.sub(r"<[^>]+>", "<graph>", r.get("reason") or "?")[:90]
                                  for r in rows if r.get("decision") not in ("forwarded", None))
    return {"entries": len(rows), "counted": sum(bool(r.get("counted")) for r in rows), "forwarded": len(forwarded),
            "outcomes": dict(collections.Counter(r.get("outcome") for r in forwarded)),
            "empty_results": sum(r.get("outcome") == "ok" and r.get("rows") == 0 for r in forwarded),
            "refused": dict(refused), "query_ms": sum(r.get("elapsed_ms") or 0 for r in forwarded)}


def tokens(entries):
    """LLM usage per model request (each message ID counted once; its last record holds the final usage)."""
    usage = {}
    for e in entries:
        message = e.get("message") or {}
        if e.get("type") == "assistant" and message.get("id") and isinstance(message.get("usage"), dict):
            usage[message["id"]] = message["usage"]
    keys = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")
    return {"model_requests": len(usage), **{k: sum(u.get(k) or 0 for u in usage.values()) for k in keys}}


def _headless_ms(trial):
    """Wall time of a headless (orchestrated) run, from its own result message; 0 when there is none."""
    run = w.RUNS / "trials" / trial / "run.json"
    return json.loads(run.read_text()).get("duration_ms", 0) if run.exists() else 0


def final(entries):
    texts = [p["text"] for e in entries if e.get("type") == "assistant"
             for p in e["message"].get("content") or [] if isinstance(p, dict) and p.get("type") == "text"]
    last = texts[-1] if texts else ""
    sparql = re.findall(r"```(?:sparql)?\s*\n(.*?)```", last, re.S)
    answer = re.split(r"(?i)final answer", last)[-1] if re.search(r"(?i)final answer", last) else last
    return last, (sparql[-1].strip() if sparql else None), answer


def _local(value):
    return re.split(r"[/#]", str(value).rstrip("/"))[-1]


def _shape(token):
    """A regex for tokens with the same letter and digit runs, e.g. P78504 -> [A-Za-z]{1}[0-9]{5}."""
    return "".join(f"[A-Za-z]{{{len(run)}}}" if run[0].isalpha() else f"[0-9]{{{len(run)}}}" if run[0].isdigit() else re.escape(run)
                   for run in re.findall(r"[A-Za-z]+|[0-9]+|[^A-Za-z0-9]+", token))


def score(question, answer_text, full_text):
    """Identifiers and per-item counts against the frozen private reference of this trial's question.

    The identifier field is the reference's string field named most like an identifier (or the first one); values
    compare by local ID, so IRI and plain forms match. Extras are answer tokens shaped like a reference identifier
    but not in the reference. A numeric field counts as correct when its value appears on the line naming the item.
    """
    reference = json.loads((w.RUNS / "private" / f"{question}.reference.json").read_text())
    items = reference["expected_answer"]
    if items and all(isinstance(i, list) for i in items):  # Rows such as [identifier, count]: read them as columns.
        items = [{f"column{n}": v for n, v in enumerate(row)} for row in items]
    present = lambda e, text: re.search(rf"(?<![A-Za-z0-9]){re.escape(e)}(?![A-Za-z0-9])", text)
    if items and isinstance(items[0], dict):  # Every string field may identify the item; use the one the answer matches best.
        strings = [k for k in items[0] if all(isinstance(i.get(k), str) for i in items)]
        numbers = [k for k in items[0] if all(isinstance(i.get(k), (int, float)) and not isinstance(i.get(k), bool) for i in items)]
        options = {k: {_local(i[k]): {n: i[n] for n in numbers} for i in items} for k in strings}
    else:
        options = {None: {_local(i): {} for i in items}}
    best = lambda text: max(options, key=lambda k: (sum(bool(present(e, text)) for e in options[k]), k is not None and -strings.index(k)))
    key = best(answer_text)
    text = answer_text if any(present(e, answer_text) for e in options[key]) else full_text
    key = best(text)
    expected = options[key]
    # A composite item ("P12345:123:DOID:4", parts joined by ':') also counts when all its parts are on one line.
    part = lambda p, line: re.search(rf"(?<![0-9]){p}(?![0-9])", line) if p.isdigit() else present(p, line)  # Asn123 holds 123.
    found = {e for e in expected if present(e, text) or ":" in e and any(
        all(part(p, line) for p in e.split(":")) for line in text.splitlines())}
    shapes = re.compile("|".join(sorted({_shape(e) for e in expected}, key=len, reverse=True))) if expected else None
    tokens = {t for t in re.findall(r"[A-Za-z0-9_:.-]+", text)} if shapes else set()
    extra = sorted({t for t in tokens if shapes.fullmatch(t) and t not in expected})
    counts = {"expected": 0, "correct": 0}
    for e in found:
        lines = [l for l in text.splitlines() if re.search(rf"(?<![A-Za-z0-9]){re.escape(e)}(?![A-Za-z0-9])", l)]
        for field, value in expected[e].items():
            counts["expected"] += 1
            counts["correct"] += any(str(value) in re.findall(r"(?<![\w.])\d+(?:\.\d+)?(?![\w.])", l.replace(e, " ")) for l in lines)
    total_counts = sum(len(v) for v in expected.values())
    return {"question": question, "identifier_field": key, "items_expected": len(expected), "items_found": len(found),
            "extra_identifier_like": len(extra), "counts_expected": total_counts, "counts_correct": counts["correct"],
            "exact": len(found) == len(expected) and not extra and counts["correct"] == total_counts}


def main(argv):
    if not argv or argv[0].startswith("-"):
        raise SystemExit(__doc__)
    trial = argv[0]
    w.collect(trial)
    transcript = sorted((w.RUNS / "trials" / trial / "transcripts").glob("*.jsonl"), key=lambda p: p.stat().st_mtime)[-1]
    entries = [json.loads(line) for line in open(transcript, encoding="utf-8") if line.strip()]
    last, sparql, answer = final(entries)
    report = {"trial": trial, "transcript": transcript.name, "isolation": isolation(trial, entries),
              "mie": mie_delivery(trial, entries), "gateway": gateway(trial),
              "session_ms": sum(e.get("durationMs", 0) for e in entries if e.get("subtype") == "turn_duration")
                            or _headless_ms(trial),
              "tokens": tokens(entries), "guidance": guidance(entries),
              "final_sparql_present": sparql is not None}
    rerun = next((r for r in json.loads((w.RUNS / "assignments.json").read_text()).get("reruns", []) if r["trial"] == trial), None)
    if rerun:
        report["corrective_rerun_of"] = rerun["rerun_of"]
    repeat = next((r["repeats"][trial] for r in json.loads((w.RUNS / "assignments.json").read_text()).get("rounds", [])
                   if trial in r.get("repeats", {})), None)
    if repeat:
        report["repeat_of"] = repeat  # A planned same-condition repeat; the condition itself is not printed.
    if "--score" in argv and trial not in w.AUTHORING:
        report["score"] = score(w.assignment(trial)[1], answer, last)
    folder = w.RUNS / "trials" / trial
    (folder / "final.txt").write_text(last, encoding="utf-8")
    (folder / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main(sys.argv[1:])
