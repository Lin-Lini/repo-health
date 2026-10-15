"""Capture a reproducible public sample across ranking quantiles, including unscored rows.

Read-only, bounded API requests. Not an expert-labelled quality benchmark.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen


def capture(base: str, output: Path, per_stratum: int = 6):
    def get(path):
        with urlopen(base.rstrip("/") + path, timeout=30) as response:
            return json.load(response)

    output.mkdir(parents=True, exist_ok=True)
    total = get("/api/v1/leaderboard/count?include_unscored=true")["total"]
    scored = get("/api/v1/leaderboard/count")["total"]
    manifest = {"base_url": base, "captured_at": datetime.now(UTC).isoformat(), "catalog_total": total,
                "catalog_scored": scored, "sampling": "fixed score quantiles plus unscored tail; not random or expert-labelled",
                "snapshots": [], "errors": []}
    seen = set()
    offsets = [0, int(scored * .1), int(scored * .25), int(scored * .5), int(scored * .75),
               int(scored * .9), max(0, scored - per_stratum), min(scored, max(0, total - per_stratum))]
    for stratum, offset in enumerate(offsets):
        page = offset // per_stratum + 1
        query = urlencode({"page_size": per_stratum, "page": page, "include_unscored": "true"})
        for row in get("/api/v1/leaderboard?" + query):
            name = row["full_name"]
            if name in seen:
                continue
            seen.add(name)
            try:
                view = get("/api/v1/repos/" + name)
                snap = view.get("snapshot")
                if not snap:
                    manifest["errors"].append({"repo": name, "reason": "not analysed"})
                    continue
                data = {**snap["sections"], "coverage": snap["coverage"], "facts": snap["facts"]}
                payload = {"source_hash": snap["content_hash"], "snapshot": data}
                filename = hashlib.sha256(name.encode()).hexdigest()[:20] + ".json"
                content = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
                (output / filename).write_text(content)
                manifest["snapshots"].append({"repo": name, "file": filename, "stratum": stratum,
                    "catalog_rank": row.get("rank"), "legacy_total": row.get("total"),
                    "language": row.get("language"), "sha256": hashlib.sha256(content.encode()).hexdigest()})
            except (HTTPError, URLError, TimeoutError, KeyError) as exc:
                manifest["errors"].append({"repo": name, "reason": str(exc)[:180]})
        (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
        print(f"stratum {stratum + 1}/{len(offsets)}: {len(manifest['snapshots'])} snapshots", flush=True)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    capture(args.base_url, args.output)
