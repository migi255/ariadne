"""Tabulate scored trials for a results report (evaluation tooling, stdlib only).

    compare.py [--overrides=FILE] TRIAL...

Reads each trial's report.json (written by `report.py TRIAL --score`) and its assignment, and prints Markdown: one row
per trial, then totals per condition. It shows conditions and question IDs, so run it only after every listed trial
is finished and scored. It never prints a question, a reference or an answer. Automatic scores still need checking
against each final.txt, as in round 3; a correction goes in an overrides file, {"tNN": {"exact": false, "note": "why"}},
and the row is marked with an asterisk.

Token cost is in input-token equivalents (ITE): input x 1, cache creation x 1.25, cache read x 0.1, output x 5.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import workspace as w  # noqa: E402

LABELS = {"A": "A (original MIE)", "E": "B (A + E1 profiles)", "G": "G (A + graph names)",
          "B": "C (Claude-researched)", "F": "D (E1-informed rewrite)"}


def labels():
    """Condition labels: the study's own (study.json "labels"), else the GlyCosmos round-3 labels."""
    return w.study().get("labels", LABELS)


def ite(tokens):
    return round(tokens["input_tokens"] + 1.25 * tokens["cache_creation_input_tokens"]
                 + 0.1 * tokens["cache_read_input_tokens"] + 5 * tokens["output_tokens"])


def row(trial, overrides=None):
    path = w.RUNS / "trials" / trial / "report.json"
    report = json.loads(path.read_text()) if path.exists() else {}
    if "score" not in report:
        raise SystemExit(f"{trial} has no scored report; run report.py {trial} --score first")
    condition, question = w.assignment(trial)
    g, s = report["gateway"], report["score"]
    return {"trial": trial, "condition": condition, "question": question, "exact": s["exact"],
            "found": f"{s['items_found']}/{s['items_expected']}", "queries": g["counted"],
            "refused": sum(g["refused"].values()), "failed": sum(n for k, n in g["outcomes"].items() if k != "ok"),
            "server_s": g["query_ms"] / 1000, "wall_s": report["session_ms"] / 1000, "ite": ite(report["tokens"]),
            "repeat_of": report.get("repeat_of") or report.get("corrective_rerun_of"), "overridden": False} | (
        {"exact": bool(overrides[trial]["exact"]), "overridden": True} if trial in (overrides or {}) else {})


def table(rows):
    out = ["| Question | Condition | Trial | Exact | Items | Counted queries | Refused | Failed | Server time | "
           "Wall time | ITE |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in sorted(rows, key=lambda r: (r["question"], r["condition"], r["trial"])):
        trial = r["trial"] + (f" (repeat of {', '.join(r['repeat_of'])})" if isinstance(r["repeat_of"], list)
                              else f" (rerun of {r['repeat_of']})" if r["repeat_of"] else "")
        out.append(f"| {r['question']} | {labels().get(r['condition'], r['condition'])} | {trial} | "
                   f"{'yes' if r['exact'] else 'no'}{'*' if r['overridden'] else ''} | {r['found']} | {r['queries']} | "
                   f"{r['refused']} | {r['failed']} | "
                   f"{r['server_s']:.1f} s | {r['wall_s']:.0f} s | {r['ite']:,} |")
    out += ["", "| Condition | Exact | Counted queries | Refused | Server time | Wall time | ITE | ITE per exact answer |",
            "|---|---|---|---|---|---|---|---|"]
    for condition in sorted({r["condition"] for r in rows}):
        rs = [r for r in rows if r["condition"] == condition]
        exact, cost = sum(r["exact"] for r in rs), sum(r["ite"] for r in rs)
        out.append(f"| {labels().get(condition, condition)} | {exact}/{len(rs)} | {sum(r['queries'] for r in rs)} | "
                   f"{sum(r['refused'] for r in rs)} | {sum(r['server_s'] for r in rs):.1f} s | "
                   f"{sum(r['wall_s'] for r in rs):.0f} s | {cost:,} | {f'{round(cost / exact):,}' if exact else '—'} |")
    return "\n".join(out)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    args = sys.argv[1:]
    overrides = json.loads(Path(args.pop(0).split("=", 1)[1]).read_text()) if args[0].startswith("--overrides=") else {}
    if not args or any(not o.get("note") for o in overrides.values()):
        raise SystemExit("give trials, and a note for every override")
    rows = [row(t, overrides) for t in args]
    print(table(rows))
    if any(r["overridden"] for r in rows):
        print("\n\\* Score corrected by hand after reading the final answer: " + "; ".join(
            f"{t}: {o['note']}" for t, o in overrides.items() if t in args))
