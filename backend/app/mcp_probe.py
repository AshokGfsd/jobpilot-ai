"""Probe remote search tool contracts without retrieving jobs."""
import json
import sys
from .external_mcp import SOURCES, is_enabled, search_mcp, status


def main():
    names = sys.argv[1:] or list(SOURCES)
    results = []
    for name in names:
        if name not in SOURCES:
            raise SystemExit("Unknown MCP source: " + name)
        if not is_enabled(name):
            results.append({"source":name,"status":"disabled","reason":status(name)["mcp_status"]})
            continue
        try:
            results.append({"status":"schema_valid",**search_mcp(name,probe=True)})
        except ValueError as exc:
            results.append({"source":name,"status":"unavailable","reason":str(exc)})
    print(json.dumps(results,indent=2))
    return int(any(r["status"] == "unavailable" for r in results))


if __name__ == "__main__":
    raise SystemExit(main())
