"""Offline regression, sensitivity and missing-evidence checks on captured snapshots.

No labels are inferred from stars, old scores or a competitor's ranking.
"""
from __future__ import annotations

import argparse
import copy
import gzip
import hashlib
import json
from collections import Counter
from datetime import timedelta
from pathlib import Path

from repohealth.methodology.engine import load_methodology, score_snapshot
from repohealth.snapshot.models import Coverage, SecurityFinding, Snapshot, SourceStatus

FIXTURES = Path(__file__).resolve().parents[1] / "tests/fixtures/methodology/public-snapshots.json.gz"


def variants(method):
    yield "baseline", method
    for cid in method["categories"]:
        for factor in (.8, 1.2):
            m = copy.deepcopy(method)
            m["categories"][cid]["weight"] *= factor
            yield f"weight.{cid}.{factor}", m
    for threshold in (.6, .8):
        m = copy.deepcopy(method)
        m["min_overall_coverage"] = threshold
        yield f"coverage.{threshold}", m
    for minimum in (3, 10):
        m = copy.deepcopy(method)
        m["min_sample_size"] = minimum
        yield f"sample.{minimum}", m
    for tau in (90, 365):
        m = copy.deepcopy(method)
        next(x for x in m["metrics"] if x["category"] == "activity")["normalize"]["tau"] = tau
        yield f"recency.{tau}", m


def control_profiles():
    """Explicit synthetic controls; not independently labelled projects."""
    base = Snapshot.model_validate_json(FIXTURES.with_name("control-profile.json").read_text())
    profiles = {"complete": base}
    for name in ("solo", "ci_3", "ci_5", "ci_10", "ci_failed", "no_tests", "no_readme",
                 "change_180d", "change_400d", "unanswered", "high_sca", "critical_sca",
                 "high_secret", "partial_security", "unverified_upload"):
        snap = base.model_copy(deep=True)
        if name == "solo":
            snap.git.human_authors_365d = 1
        elif name in {"ci_3", "ci_5", "ci_10"}:
            snap.ci.runs = snap.ci.runs[:int(name.split("_")[1])]
        elif name == "ci_failed":
            for run in snap.ci.runs:
                run.status = "failed"
        elif name == "no_tests":
            snap.code.test_files = snap.code.nonempty_test_files = snap.code.test_definition_files = 0
        elif name == "no_readme":
            snap.files.readme.present = False
            snap.files.readme.content_sections = []
        elif name.startswith("change_"):
            snap.git.last_change_at = snap.collected_at - timedelta(days=int(name[7:-1]))
        elif name == "unanswered":
            for issue in snap.issues.items:
                issue.first_response_hours = None
        elif name == "partial_security":
            snap.coverage["security"] = Coverage(status=SourceStatus.PARTIAL)
        elif name == "unverified_upload":
            snap.security.source = "upload"
        else:
            severity, kind = name.split("_")
            snap.security.findings.append(SecurityFinding(kind=kind, severity=severity, status="open"))
        profiles[name] = snap
    return profiles


def validate_controls(versions):
    profiles = control_profiles()
    values = {name: [] for name in profiles}
    places = {name: [] for name in profiles}
    failures = []
    checks = 0
    for variant, method in versions:
        results = {name: score_snapshot(snap, methodology=method, with_recommendations=False)
                   for name, snap in profiles.items()}
        for name, result in results.items():
            checks += 1
            valid = 0 <= result.assessment["lower"] <= result.assessment["upper"] <= 100
            if result.total is not None:
                valid &= result.total <= results["complete"].total
                values[name].append(result.total)
                places[name].append(1 + sum(r.total is not None and r.total > result.total for r in results.values()))
            if name == "solo":
                valid &= result.total == results["complete"].total
            if name in {"partial_security", "unverified_upload"}:
                valid &= result.total is None
            if name in {"high_sca", "critical_sca", "high_secret"}:
                valid &= result.assessment["upper"] <= {"high_sca": 69, "critical_sca": 39, "high_secret": 29}[name]
            if not valid:
                failures.append({"control": name, "variant": variant, "check": "control contract"})
    baseline = {name: score_snapshot(snap, with_recommendations=False).total for name, snap in profiles.items()}
    return checks, failures, {name: {"baseline": baseline[name], "eligible_variants": len(values[name]),
            "score_range": [min(values[name]), max(values[name])] if values[name] else None,
            "rank_range": [min(places[name]), max(places[name])] if places[name] else None} for name in profiles}


def validate(fixtures=FIXTURES):
    content = fixtures.read_bytes()
    data = json.loads(gzip.decompress(content))
    method = load_methodology()
    versions = list(variants(method))
    results = []
    failures = []
    checks = 0
    counts = {name: 0 for name, _ in versions}
    blocked = Counter()
    for item in data["snapshots"]:
        snap = Snapshot.model_validate(item["snapshot"])
        base = score_snapshot(snap, with_recommendations=False)
        values = []
        for name, meth in versions:
            result = score_snapshot(snap, methodology=meth, with_recommendations=False)
            lo, hi = result.assessment["lower"], result.assessment["upper"]
            counts[name] += int(result.total is not None)
            checks += 1
            valid = ((lo is hi is None) if snap.meta.is_empty or snap.size_class == "empty" else
                     (0 <= lo <= hi <= 100 and 0 <= result.confidence <= 1 and
                      (result.total is None or result.total == lo)))
            if not valid:
                failures.append({"repo": item["repo"], "check": "range", "variant": name})
            if lo is not None:
                values.append(lo)
        # Source deletion must not create a better eligible result. The presence
        # of risk caps can lower the upper bound, so only ranking claims are tested.
        for source in snap.coverage:
            masked = snap.model_copy(deep=True)
            masked.coverage[source] = Coverage(status=SourceStatus.UNAVAILABLE)
            result = score_snapshot(masked, with_recommendations=False)
            checks += 1
            if result.total is not None and (base.total is None or result.total > base.total):
                failures.append({"repo": item["repo"], "check": "masking", "source": source})
        # Cosmetic inflation must not buy points in any real snapshot.
        padded = snap.model_copy(deep=True)
        if padded.code:
            padded.code.todo_total = padded.code.todo_old_180d = 0
            padded.code.test_lines *= 100
        if padded.files:
            padded.files.readme.length *= 100
            padded.files.readme.sections *= 10
        if padded.git:
            padded.git.human_authors_365d = 10000
            padded.git.meaningful_commits_90d = 10000
        same = score_snapshot(padded, with_recommendations=False)
        checks += 1
        if same.assessment != base.assessment:
            # Contributor context changes are descriptive, never scoring inputs.
            before = {k:v for k,v in base.assessment.items() if k != "context"}
            after = {k:v for k,v in same.assessment.items() if k != "context"}
            if before != after:
                failures.append({"repo": item["repo"], "check": "cosmetic inflation"})
        blocked.update(cid for cid in method["required_categories"] if base.categories[cid].status != "ok")
        results.append({"repo": item["repo"], "stratum": item["stratum"], "language": snap.meta.language,
                        "source_hash": item["source_hash"], "collected_at": snap.collected_at.isoformat(),
                        "total": base.total, "lower": base.assessment["lower"], "upper": base.assessment["upper"],
                        "coverage": base.coverage_pct, "required_missing": [c for c in method["required_categories"] if base.categories[c].status != "ok"],
                        "lower_sensitivity": [min(values), max(values)] if values else None})
    control_checks, control_failures, controls = validate_controls(versions)
    return {"methodology_version": method["version"], "fixture_sha256": hashlib.sha256(content).hexdigest(),
            "sampling": data["sampling"], "captured_at": data["captured_at"], "catalog_total": data["catalog_total"],
            "snapshots": len(results), "languages": dict(Counter(r["language"] or "unknown" for r in results)),
            "checks": checks + control_checks, "failures": failures + control_failures, "eligible_by_variant": counts,
            "synthetic_controls": controls,
            "required_missing_counts": dict(blocked), "results": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", type=Path, default=FIXTURES)
    parser.add_argument("--output", type=Path, default=Path("docs/validation-2.2.json"))
    args = parser.parse_args()
    report = validate(args.fixtures)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({k:v for k,v in report.items() if k != "results"}, ensure_ascii=False, indent=2))
    raise SystemExit(bool(report["failures"]))
