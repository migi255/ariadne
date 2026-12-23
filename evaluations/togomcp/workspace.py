"""Evaluation workspace for the TogoMCP proof of concept: set up, freeze, verify and collect (stdlib only).

    workspace.py init                         copy TogoMCP's data, create MIE variants A-D and MCP configs
    workspace.py set-variant B|C|D FILE       install a glycosmos.yaml into a variant that is not yet frozen
    workspace.py new-variant E|F|G            create a further variant slot from A's files (round 3 and its control)
    workspace.py freeze A-G                   record SHA-256 of every file and make the variant read-only
    workspace.py verify A-G                   fail unless the variant matches its frozen manifest
    workspace.py check-d                      fail if D changes any SPARQL, verified block or check of C
    workspace.py freeze-question ID SOURCE    freeze the last ```json block of a session (SOURCE = session ID such as
                                              author-Q, read from its transcript) as private question ID
    workspace.py assign SEED [OPTIONS] [QUESTIONS...]
                                              randomly map new trials (numbered after existing ones) to (condition,
                                              question); options --conditions=, --pairs=, --repeat (see assign)
    workspace.py mcp-config TRIAL             write the MCP configuration for one trial or authoring session
    workspace.py rerun NEW OF NOTE            record trial NEW as a corrective rerun of OF (same condition and question)
    workspace.py trial-prompt TRIAL           the trial's standard answering prompt, built from the frozen question
                                              file (used by start_session.sh; never print it in a development session)
    workspace.py collect TRIAL                copy the trial's Claude Code transcript into its run record

Everything lives under the git-ignored .local-eval/togomcp-runs/. Trial sessions run in opaque directories
under ~/.cache/mcp-trials/ so no repository status or instructions reach them.

Another study uses its own run and session directories (EVAL_RUNS, EVAL_SESSIONS). Its database name and prompt
label are set at init (EVAL_DATABASE, EVAL_LABEL) and kept in its study.json; the defaults are GlyCosmos.
Optional study.json keys: "advice_conditions" lists conditions that also get Ariadne's advice server; with
"advice_mode": "attached", their TogoMCP server also runs behind advice_relay.py. Further keys
(the GlyGen study): "prompt" replaces the answering prompt (with {label}); "native" names
a condition served by a study's own native MCP server ("native_server": its launcher, "native_budget": its call
budget) instead of a TogoMCP variant; "native_authoring" lists authoring sessions that get that server as well.
"""

import csv
import hashlib
import io
import json
import os
import re
import shutil
import stat
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
UPSTREAM = ROOT / ".local-eval" / "togomcp"
RUNS = Path(os.environ.get("EVAL_RUNS") or ROOT / ".local-eval" / "togomcp-runs")
SESSIONS = Path(os.environ.get("EVAL_SESSIONS") or Path.home() / ".cache" / "mcp-trials")
PORT = 18890
CONDITIONS = ("A", "B", "C", "D", "E", "F", "G")
TRIALS = 12


def study():
    """The study's database name and prompt label (GlyCosmos unless the run directory says otherwise)."""
    path = RUNS / "study.json"
    return json.loads(path.read_text()) if path.exists() else {"database": "glycosmos", "label": "GlyCosmos"}


def mie_name():
    return f"{study()['database']}.yaml"


def writable(path, on):
    mode = path.stat().st_mode
    path.chmod(mode | stat.S_IWUSR if on else mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))


def init():
    if RUNS.exists():
        raise SystemExit("workspace already exists; remove it deliberately before re-creating")
    shutil.copytree(UPSTREAM / "togo_mcp" / "data", RUNS / "data")
    for path in [RUNS / "data", *(RUNS / "data").rglob("*")]:
        writable(path, True)
    registry = RUNS / "data" / "resources" / "endpoints.csv"
    rows = list(csv.reader(io.StringIO(registry.read_text(encoding="utf-8"))))
    database = os.environ.get("EVAL_DATABASE", "glycosmos")
    if not re.fullmatch(r"[a-z][a-z0-9_]{1,31}", database):
        raise SystemExit("EVAL_DATABASE must be a short lowercase name")
    (RUNS / "study.json").write_text(json.dumps({"database": database, "label": os.environ.get("EVAL_LABEL", "GlyCosmos")}) + "\n")
    hits = [row for row in rows if row and row[0] == database]
    if database == "glycosmos" and len(hits) != 1:
        raise SystemExit("expected exactly one glycosmos row in endpoints.csv")
    if hits:
        hits[0][1] = f"http://127.0.0.1:{PORT}/sparql"  # The relay; every other database stays unreachable.
    else:  # A study database unknown to TogoMCP: one new row, reached only through the relay.
        rows.append([database, f"http://127.0.0.1:{PORT}/sparql", database, ""])
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(rows)
    registry.write_text(out.getvalue(), encoding="utf-8")
    shutil.rmtree(RUNS / "data" / "mie")
    for condition in CONDITIONS:
        shutil.copytree(UPSTREAM / "togo_mcp" / "data" / "mie", RUNS / "mie" / condition)
        for path in [RUNS / "mie" / condition, *(RUNS / "mie" / condition).iterdir()]:
            writable(path, True)
    (RUNS / "relay-port").write_text(f"{PORT}\n")
    (RUNS / "gateway.json").write_text(json.dumps({
        "upstream": "", "proxy": None, "allow_graphs": [], "scope_mode": "strict",
        "max_queries": 30, "max_response_bytes": 2000000, "server_timeout_seconds": 60, "client_grace_seconds": 15,
        "note": "upstream and allow_graphs stay empty until the user approves the mirror configuration"}, indent=2) + "\n")
    trials = [f"t{number:02d}" for number in range(1, TRIALS + 1)]
    (RUNS / "mcp").mkdir()
    (RUNS / "trials").mkdir()
    (RUNS / "assignments.json").write_text(json.dumps(
        {"note": "fill in before the trials: trial -> [condition, question]; kept private to the operator",
         "trials": {t: None for t in trials}}, indent=2) + "\n")
    print(f"workspace created at {RUNS}")


AUTHORING = {"author-B": ("A", "60"),  # The B author starts from the original MIE, with its own query budget.
             "author-Q": ("A", "80"),  # The independent question author: original MIE only, its own budget.
             "author-Q3": ("A", "120"),  # Round 3: three independent questions, original MIE only.
             "author-M": ("C", "80"),    # Maintenance study: questions on the changed data, corrected documentation.
             "author-QG": ("B", "80"),   # GlyGen study: four questions; B's documentation and the native server.
             "author-QG2": ("B", "100"),  # GlyGen round 2: two hard questions; B's documentation and the native server.
             "author-QG3": ("B", "100"),  # GlyGen round 3: two new hard questions; never sees any Ariadne package.
             "author-GC3": ("A", "120"),  # GlyCosmos 3-condition study: original MIE only; never the coworker's MIE or Ariadne.
             "author-GC4": ("A", "120"),  # GlyCosmos held-out study with attached advice: the same blind author role.
             "check-B": ("B", "1"),    # MIE delivery check for B before a trial (the gateway needs a positive budget).
             "check": ("A", None)}      # The interactive setup check, normally against the mock.


def new_variant(condition):
    """A further variant slot holding A's files, to be given its own glycosmos.yaml and frozen."""
    target = RUNS / "mie" / condition
    if condition not in ("E", "F", "G") or target.exists():
        raise SystemExit("new variants are E, F or G, created once")
    shutil.copytree(RUNS / "mie" / "A", target)
    for path in [target, *target.iterdir()]:
        writable(path, True)
    print(f"{condition} created from A's files; install glycosmos.yaml with set-variant, then freeze")


def assign(seed, *args):
    """Shuffle every (condition, question) pair onto new trial IDs; earlier rounds stay recorded unchanged.

    Leading options: ``--conditions=A,E,B,F`` selects the round's variant slots (default A-D) for the cross product
    with the questions; ``--pairs=G:q3,A:q4`` gives explicit pairs instead (no questions then). A question may gain a
    new condition later (the round-3 control). A (condition, question) pair is assigned twice only with ``--repeat``:
    the new trial gets a new ID, and the round records which earlier trials it repeats.
    """
    import random
    options = {}
    while args and args[0].startswith("--"):
        key, _, value = args[0][2:].partition("=")
        if key not in ("conditions", "pairs", "repeat") or key in options or (key == "repeat") == bool(value):
            raise SystemExit(f"unknown or repeated option {args[0]}")
        options[key], args = value, args[1:]
    questions = args
    if "pairs" in options:
        if "conditions" in options or questions:
            raise SystemExit("--pairs replaces --conditions and the question list")
        pairs = [tuple(p.split(":", 1)) for p in options["pairs"].split(",")]
        if any(len(p) != 2 for p in pairs) or len(set(pairs)) != len(pairs):
            raise SystemExit("--pairs takes distinct CONDITION:QUESTION items")
    else:
        conditions = tuple(options["conditions"].split(",")) if "conditions" in options else CONDITIONS[:4]
        pairs = [(c, q) for c in conditions for q in questions]
    if not pairs:
        raise SystemExit("give frozen question IDs (see freeze-question)")
    if any(c not in CONDITIONS or not (RUNS / "mie" / f"{c}.manifest.json").exists() and c != study().get("native")
           for c, _ in pairs):
        raise SystemExit("conditions must be frozen variant slots or the study's native condition")
    if any(not (RUNS / "private" / f"{q}.sha256").exists() for _, q in pairs):
        raise SystemExit("give frozen question IDs (see freeze-question)")
    record = RUNS / "assignments.json"
    data = json.loads(record.read_text()) if record.exists() else {"trials": {}}
    earlier = {}
    for trial, value in data["trials"].items():
        if value:
            earlier.setdefault(tuple(value), []).append(trial)
    repeated = [p for p in pairs if p in earlier]
    if repeated and "repeat" not in options:
        raise SystemExit("a condition is already assigned to one of these questions; pass --repeat to run it again")
    names = list(data["trials"]) + [p.name for p in (RUNS / "trials").iterdir()]
    start = 1 + max([int(m.group(1)) for n in names if (m := re.match(r"t(\d+)", n))] or [0])
    random.Random(int(seed)).shuffle(pairs)
    trials = {f"t{start + i:02d}": list(p) for i, p in enumerate(pairs)}
    data["trials"].update(trials)
    entry = {"seed": int(seed), "questions": sorted({q for _, q in pairs}), "trials": list(trials)}
    if repeated:
        entry["repeats"] = {t: earlier[tuple(p)] for t, p in trials.items() if tuple(p) in earlier}
    data.setdefault("rounds", []).append(entry)
    record.write_text(json.dumps(data, indent=2) + "\n")
    record.chmod(0o600)
    print(f"assigned {', '.join(trials)}; the mapping stays in assignments.json and is not shown to trial sessions")


def transcript_texts(path):
    """Assistant message texts of a Claude Code transcript (JSONL), verbatim and in order."""
    texts = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        message = entry.get("message") if isinstance(entry, dict) else None
        if entry.get("type") == "assistant" and isinstance(message, dict) and isinstance(message.get("content"), list):
            texts += [part["text"] for part in message["content"] if isinstance(part, dict) and part.get("type") == "text"]
    return texts


def session_transcript(session):
    folder = Path.home() / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(SESSIONS / session))
    found = sorted(folder.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
    if not found:
        raise SystemExit(f"no transcript for session {session} under {folder}")
    return found[-1]


PROMPT = ("Answer the question below about the {label} database using the TogoMCP tools. At the end, give the final SPARQL "
          "query you relied on and the final answer as a list of values.\n\nQuestion: ")


def assignment(trial):
    found = json.loads((RUNS / "assignments.json").read_text())["trials"].get(trial)
    if not found:
        raise SystemExit(f"{trial} has no condition assigned in assignments.json")
    return found


def trial_prompt(trial):
    """The exact standard prompt with the frozen question text; its file hash must match the frozen record."""
    question = assignment(trial)[1]
    path = RUNS / "private" / f"{question}.txt"
    recorded = dict(line.split("  ")[::-1] for line in (RUNS / "private" / f"{question}.sha256").read_text().splitlines())
    if hashlib.sha256(path.read_bytes()).hexdigest() != recorded[f"{question}.txt"]:
        raise SystemExit(f"{question}.txt differs from its frozen hash")
    return study().get("prompt", PROMPT).format(label=study()["label"]) + path.read_text(encoding="utf-8").strip()


def rerun(new, of, note):
    """A corrective rerun: same condition and question as OF, recorded apart from the blinded rounds."""
    record = RUNS / "assignments.json"
    data = json.loads(record.read_text())
    if new in data["trials"] or (RUNS / "trials" / new).exists() or not re.fullmatch(r"t[0-9]+", new):
        raise SystemExit(f"{new} must be a new trial ID")
    data["trials"][new] = list(assignment(of))
    data.setdefault("reruns", []).append({"trial": new, "rerun_of": of, "note": note})
    record.write_text(json.dumps(data, indent=2) + "\n")
    record.chmod(0o600)
    print(f"{new} recorded as a corrective rerun of {of}; the condition is not shown")


def freeze_question(name, source):
    """Freeze one question, or several from one block: NAME may be "q3,q4,q5" for a block {"questions": [...]}."""
    names = name.split(",")
    if len(names) > 1:
        path = Path(source) if Path(source).is_file() else session_transcript(source)
        texts = transcript_texts(path) if path.suffix == ".jsonl" else [path.read_text(encoding="utf-8")]
        blocks = [b for text in texts for b in re.findall(r"```json\s*\n(.*?)```", text, re.S)]
        record = json.loads(blocks[-1]) if blocks else {}
        items = record.get("questions") if isinstance(record, dict) else None
        if not isinstance(items, list) or len(items) != len(names):
            raise SystemExit(f"the last ```json block needs a \"questions\" list of {len(names)} items")
        for single, item in zip(names, items):
            scratch = RUNS / "private" / f".{single}.json"
            scratch.parent.mkdir(mode=0o700, exist_ok=True)
            scratch.write_text("```json\n" + json.dumps(item, ensure_ascii=False) + "\n```\n", encoding="utf-8")
            try:
                _freeze_one(single, scratch, path)
            finally:
                scratch.unlink()
        return
    _freeze_one(name, source)


def _freeze_one(name, source, recorded_source=None):
    """Store the author's last ```json block privately: question text apart from its reference, both hashed.

    SOURCE is a session ID (its newest transcript is read: assistant text kept verbatim) or a file. A Claude Code
    /export is rendered terminal text without Markdown fences, so it cannot carry the block; use the session ID.
    """
    private = RUNS / "private"
    if not re.fullmatch(r"q[0-9]+", name) or (private / f"{name}.sha256").exists():
        raise SystemExit("question ID must be new and look like q2")
    path = Path(source) if Path(source).is_file() else session_transcript(source)
    texts = transcript_texts(path) if path.suffix == ".jsonl" else [path.read_text(encoding="utf-8")]
    blocks = [b for text in texts for b in re.findall(r"```json\s*\n(.*?)```", text, re.S)]
    if not blocks:
        raise SystemExit("no ```json block found; a /export file has its fences stripped, so give the session ID "
                         "(for example author-Q) to read its transcript instead")
    try:
        record = json.loads(blocks[-1])
    except ValueError as error:
        raise SystemExit(f"the last ```json block is not valid JSON ({error.msg} at line {error.lineno})") from None
    keys = {"question", "reference_sparql", "expected_answer", "graphs", "verification"}
    if not isinstance(record, dict) or not keys <= set(record) or not str(record["question"]).strip():
        raise SystemExit(f"the JSON block needs {sorted(keys)}")
    private.mkdir(mode=0o700, exist_ok=True)
    question = str(record["question"]).strip() + "\n"
    reference = json.dumps(record, indent=2, ensure_ascii=False) + "\n"
    (private / f"{name}.txt").write_text(question, encoding="utf-8")
    (private / f"{name}.reference.json").write_text(reference, encoding="utf-8")
    digest = {f: hashlib.sha256((private / f).read_bytes()).hexdigest() for f in (f"{name}.txt", f"{name}.reference.json")}
    (private / f"{name}.sha256").write_text("".join(f"{h}  {f}\n" for f, h in digest.items()))
    (private / f"{name}.frozen_at").write_text(__import__("datetime").datetime.now().astimezone().isoformat() + "\n")
    origin = Path(recorded_source) if recorded_source else path
    (private / f"{name}.source").write_text(f"{origin}\nsha256 {hashlib.sha256(origin.read_bytes()).hexdigest()}\n")
    for path in private.glob(f"{name}.*"):
        path.chmod(0o400)
    print(f"{name} frozen (question {digest[name + '.txt'][:12]}, reference {digest[name + '.reference.json'][:12]})")


def native_server(trial, budget):
    interval = study().get("native_interval")  # Rate limit between API calls (seconds), when the study sets one.
    return {"type": "stdio", "command": str(ROOT / study()["native_server"]),
            "args": [trial, str(budget)] + ([str(interval)] if interval else [])}


def mcp_config(trial):
    servers, info = {}, study()
    if trial in AUTHORING:
        condition, budget = AUTHORING[trial]
        args = [condition, trial] + ([budget] if budget else [])
        if trial in info.get("native_authoring", {}):  # Its own run directory: one socket and log per server.
            servers["glygen"] = native_server(trial + "-native", info["native_authoring"][trial])
    else:
        condition, args = assignment(trial)[0], [assignment(trial)[0], trial]
    if condition == info.get("native") and trial not in AUTHORING:
        servers["glygen"] = native_server(trial, info["native_budget"])
    else:
        servers["togomcp"] = {"type": "stdio", "command": str(ROOT / "evaluations" / "togomcp" / "serve_isolated.sh"), "args": args}
    if trial not in AUTHORING and condition in info.get("advice_conditions", ()):  # Ariadne's advice tool, this condition only.
        servers["ariadne"] = {"type": "stdio", "command": str(ROOT / "evaluations" / "togomcp" / "serve_advice.sh"), "args": [trial]}
        if info.get("advice_mode") == "attached" and "togomcp" in servers:  # Advice also attached to run_sparql results.
            togo = servers["togomcp"]
            servers["togomcp"] = {"type": "stdio", "command": str(ROOT / ".venv" / "bin" / "python"),
                                  "args": ["-I", "-u", str(ROOT / "evaluations" / "togomcp" / "advice_relay.py"),
                                           str(RUNS / "advice" / "package.json"), str(RUNS / "trials" / trial / "advice-attached.jsonl"),
                                           "--", togo["command"], *togo["args"]]}
    config = {"mcpServers": servers}
    if "EVAL_RUNS" in os.environ:  # Another study: the servers must use the same run directory.
        for server in servers.values():
            server["env"] = {"EVAL_RUNS": str(RUNS)}
    path = RUNS / "mcp" / f"{trial}.json"
    path.write_text(json.dumps(config, indent=2) + "\n")
    (SESSIONS / trial).mkdir(parents=True, exist_ok=True)
    return path


def manifest(condition):
    folder = RUNS / "mie" / condition
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.iterdir())}


def set_variant(condition, source):
    if condition == "A":
        raise SystemExit("A is the unchanged upstream MIE")
    if (RUNS / "mie" / f"{condition}.manifest.json").exists():
        raise SystemExit(f"{condition} is frozen")
    data = Path(source).read_bytes()
    if not re.search(rb"(?m)^mie_spec:\s*3\b", data):
        raise SystemExit("not an MIE v3 file")
    (RUNS / "mie" / condition / mie_name()).write_bytes(data)
    print(f"{condition}/{mie_name()} <- {source} ({hashlib.sha256(data).hexdigest()})")


def freeze(condition):
    record = RUNS / "mie" / f"{condition}.manifest.json"
    if record.exists():
        raise SystemExit(f"{condition} is already frozen")
    sums = manifest(condition)
    record.write_text(json.dumps(sums, indent=2, sort_keys=True) + "\n")
    folder = RUNS / "mie" / condition
    for path in [*folder.iterdir(), folder, record]:
        writable(path, False)
    print(f"{condition} frozen: {mie_name()} {sums[mie_name()]}")


def verify(condition):
    record = RUNS / "mie" / f"{condition}.manifest.json"
    if not record.exists() or json.loads(record.read_text()) != manifest(condition):
        raise SystemExit(f"variant {condition} is not frozen or differs from its manifest")


def check_d():
    try:
        import yaml
    except ImportError:
        raise SystemExit("check-d needs PyYAML (the system python3 has it)") from None
    c, d = (yaml.safe_load((RUNS / "mie" / x / "glycosmos.yaml").read_text(encoding="utf-8")) for x in ("C", "D"))
    def fixed(doc):  # Everything except explanatory prose must be identical.
        prose = {"intent", "teaches", "question"}
        examples = [{k: v for k, v in e.items() if k not in prose} for e in doc.get("examples", [])]
        rest = {k: v for k, v in doc.items() if k != "examples"}
        return examples, rest
    if fixed(c) != fixed(d):
        raise SystemExit("D differs from C outside intent/teaches/question: SPARQL, evidence or checks changed")
    print("D keeps every query, verified block, trap check and section of C; only explanations differ")


def collect(trial):
    folder = SESSIONS / trial
    mangled = re.sub(r"[^A-Za-z0-9]", "-", str(folder))
    source = Path.home() / ".claude" / "projects" / mangled
    target = RUNS / "trials" / trial / "transcripts"
    target.mkdir(parents=True, exist_ok=True)
    copied = [shutil.copy2(p, target) for p in sorted(source.glob("*.jsonl"))] if source.exists() else []
    print(f"{len(copied)} transcript(s) copied to {target}")


def main(argv):
    command, args = (argv[0], argv[1:]) if argv else ("", [])
    actions = {"init": (init, 0), "set-variant": (set_variant, 2), "freeze": (freeze, 1), "verify": (verify, 1),
               "check-d": (check_d, 0), "collect": (collect, 1), "mcp-config": (lambda t: print(mcp_config(t)), 1),
               "assign": (assign, -1), "freeze-question": (freeze_question, 2), "rerun": (rerun, 3),
               "new-variant": (new_variant, 1),
               "trial-prompt": (lambda t: sys.stdout.write(trial_prompt(t)), 1)}
    arity = actions.get(command, (None, None))[1]
    if command not in actions or (len(args) < -arity if arity < 0 else len(args) != arity):
        raise SystemExit(__doc__)
    if command in ("freeze", "verify", "set-variant") and args[0] not in CONDITIONS:
        raise SystemExit("condition must be one of " + ", ".join(CONDITIONS))
    actions[command][0](*args)


if __name__ == "__main__":
    main(sys.argv[1:])
