#!/usr/bin/env python3
"""Compare two memory_diag=tracemalloc_top snapshots (standard library only).

usage: compare_two_memory_diag.py OLD.json NEW.json [rows]
"""
import json
import sys


def load(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if "top_allocations" not in data:
        sys.exit("%s: no 'top_allocations' (tracing not started or error response?): %s"
                 % (path, json.dumps(data)[:200]))
    return data


def sites(data):
    return {(a["file"], a["line"]): (a["size_bytes"], a["count"]) for a in data["top_allocations"]}


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__.strip())
    old, new = load(sys.argv[1]), load(sys.argv[2])
    rows = int(sys.argv[3]) if len(sys.argv) > 3 else 10
    for key in ("traced_current_bytes", "traced_peak_bytes"):
        print("%-22s %12d -> %12d  (%+d)" % (key, old[key], new[key], new[key] - old[key]))
    a, b = sites(old), sites(new)
    delta = sorted(((b.get(k, (0, 0))[0] - a.get(k, (0, 0))[0], k) for k in set(a) | set(b)),
                   reverse=True)
    print("\n%12s %12s %10s  site (a site missing from one list counts as 0)"
          % ("delta_bytes", "new_bytes", "new_count"))
    for d, k in delta[:rows]:
        size, count = b.get(k, (0, 0))
        print("%+12d %12d %10d  %s:%d" % (d, size, count, k[0], k[1]))


if __name__ == "__main__":
    main()
