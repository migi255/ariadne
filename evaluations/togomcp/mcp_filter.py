"""Pass TogoMCP's MCP stdout through unchanged, except one annotation on get_MIE_file (evaluation tooling).

Claude Code moves any MCP text result over 50,000 characters to a file the trial session cannot read. The documented
override is a per-tool `_meta["anthropic/maxResultSizeChars"]` in `tools/list`, which the pinned TogoMCP does not set.
Adding it to get_MIE_file delivers every frozen MIE inline; no result content, and no other tool, is changed.

    ... togomcp | mcp_filter.py [--all]

With --all (the GlyGen study, every condition alike), every tool gets the annotation, so no tool result over 50,000
characters is moved to a file the session cannot read.
"""

import json
import sys

LIMIT = 200000  # Characters; Claude Code's ceiling for the annotation is 500,000.


def annotate(line, every=False):
    try:
        message = json.loads(line)
    except ValueError:
        return line
    tools = message.get("result", {}).get("tools") if isinstance(message, dict) and isinstance(message.get("result"), dict) else None
    if not isinstance(tools, list) or not any(isinstance(t, dict) and (every or t.get("name") == "get_MIE_file") for t in tools):
        return line
    for tool in tools:
        if isinstance(tool, dict) and (every or tool.get("name") == "get_MIE_file"):
            tool.setdefault("_meta", {})["anthropic/maxResultSizeChars"] = LIMIT
    return json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n"


if __name__ == "__main__":
    every = sys.argv[1:] == ["--all"]
    for line in sys.stdin:
        sys.stdout.write(annotate(line, every))
        sys.stdout.flush()
