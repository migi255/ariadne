"""Run the M1c evaluation; write raw records and the summary (default evaluations/m1c/results.json)."""

import json
from pathlib import Path
import sys

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "src"), str(Path(__file__).resolve().parent)]
from harness import evaluate, summarize  # noqa: E402

records = evaluate()
summary = summarize(records)
target = Path(__file__).with_name(sys.argv[1] if len(sys.argv) > 1 else "results.json")
target.write_text(json.dumps({"summary": summary, "records": records}, indent=1, sort_keys=True) + "\n")
print(json.dumps(summary, indent=1, sort_keys=True))
