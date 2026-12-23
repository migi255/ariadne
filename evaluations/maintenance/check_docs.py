"""Run every example query of an MIE document against a local N-Quads file (evaluation tooling, offline).

    check_docs.py DOC.yaml DATA.nq

Prints, per example, the number of result rows and the first row (an aggregate's value), and exits non-zero if
any example returns no rows or only a zero count. Used to verify each document against the state it describes,
and to show which examples of a stale document fail silently on the changed data.
"""

import json
import subprocess
import sys

import rdflib.plugins.sparql
from rdflib import Dataset

rdflib.plugins.sparql.SPARQL_LOAD_GRAPHS = False
rdflib.plugins.sparql.SPARQL_DEFAULT_GRAPH_UNION = False


def main(doc, data_path):
    # PyYAML lives in the system python3, rdflib in the project venv: read the YAML there, as JSON.
    loaded = subprocess.run(["python3", "-I", "-c", "import json, sys, yaml; print(json.dumps(yaml.safe_load(open(sys.argv[1]))))", doc],
                            check=True, capture_output=True, text=True).stdout
    examples = json.loads(loaded)["examples"]
    data = Dataset()
    data.parse(data_path, format="nquads")
    empty = []
    for example in examples:
        rows = [tuple(str(v) for v in row) for row in data.query(example["sparql"])]
        zero = not rows or rows == [("0",)]
        empty += [example["id"]] if zero else []
        print(f"{example['id']}: {len(rows)} rows, first {rows[0] if rows else None}{'  <- EMPTY' if zero else ''}")
    return 1 if empty else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
