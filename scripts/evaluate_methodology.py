"""Replay saved snapshots under both versions; no writes to a running service.

python scripts/evaluate_methodology.py --snapshots data/evaluation --output reports_out/evaluation.json
Add --fetch-public https://host --limit 12 to save a purposive leaderboard sample first.
"""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
from urllib.request import urlopen

from repohealth.methodology.engine import METHODOLOGY_PATH, load_methodology, score_snapshot
from repohealth.snapshot.models import Snapshot


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshots", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--fetch-public", help="Explicit public API base URL; omit for offline replay")
    parser.add_argument("--limit", type=int, default=12)
    args = parser.parse_args()
    args.snapshots.mkdir(parents=True, exist_ok=True)
    if args.fetch_public:
        def get(path):
            with urlopen(args.fetch_public.rstrip("/") + path, timeout=30) as response:
                return json.load(response)
        rows = get(f"/api/v1/leaderboard?page_size={max(1, min(args.limit, 200))}")
        for row in rows:
            view = get("/api/v1/repos/" + row["full_name"])
            snap = view["snapshot"]
            data = {**snap["sections"], "coverage": snap["coverage"], "facts": snap["facts"]}
            (args.snapshots / (row["full_name"].replace("/", "__") + ".json")).write_text(
                json.dumps({"source_hash": snap["content_hash"], "snapshot": data}, ensure_ascii=False, indent=2))
    legacy = load_methodology(str(METHODOLOGY_PATH.with_name("legacy-1.6.yaml")))
    rows = []
    for path in sorted(args.snapshots.glob("*.json")):
        data = json.loads(path.read_text())
        snap = Snapshot.model_validate(data.get("snapshot", data))
        old = score_snapshot(snap, methodology=legacy, with_recommendations=False)
        new = score_snapshot(snap, with_recommendations=False)
        sensitivity = {}
        for name, weights in {"equal": dict.fromkeys(new.categories, 1),
                              "legacy": {k:c["weight"] for k,c in legacy["categories"].items()}}.items():
            method = copy.deepcopy(load_methodology())
            for cid, weight in weights.items():
                method["categories"][cid]["weight"] = weight
            alternative = score_snapshot(snap, methodology=method, with_recommendations=False)
            sensitivity[name] = {"lower": alternative.assessment["lower"], "upper": alternative.assessment["upper"],
                                 "eligible": alternative.assessment["eligible"]}
        rows.append({"repo": f"{snap.meta.org}/{snap.meta.slug}", "collected_at": snap.collected_at.isoformat(),
                     "source_hash": data.get("source_hash"), "replay_hash": snap.content_hash(),
                     "legacy": old.total, "current": new.total, "lower": new.assessment["lower"],
                     "upper": new.assessment["upper"], "coverage": new.coverage_pct,
                     "reasons": new.assessment["reasons"], "weight_sensitivity": sensitivity})
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"sampling": "purposive snapshot replay; no independent quality labels",
                                      "results": rows}, ensure_ascii=False, indent=2) + "\n")
    print(f"Replayed {len(rows)} snapshots: {args.output}")


if __name__ == "__main__":
    main()
