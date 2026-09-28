from __future__ import annotations

import os
import re

from repohealth.collectors.base import CollectorResult, Context, fact
from repohealth.snapshot.models import SourceStatus, TreeStats

TEST_PATH = re.compile(r"(^|/)(tests?|spec|__tests__|e2e|testing)(/|$)|(_test\.[a-z]+$)|(\.test\.[a-z]+$)|(\.spec\.[a-z]+$)|(^|/)test_[^/]+\.py$", re.I)


def collect_tree(ctx: Context) -> CollectorResult:
    entries, truncated = ctx.client.tree(ctx.org, ctx.slug, revision=ctx.meta.head_sha or ctx.meta.default_branch,
                                         recursive=True, max_pages=ctx.settings.cap_tree_pages)
    if not entries:
        return CollectorResult("tree", SourceStatus.NOT_APPLICABLE, TreeStats(), note="пустое дерево")
    stats = TreeStats(truncated=truncated)
    ext: dict[str, int] = {}
    for e in entries:
        path = e.get("path") or e.get("name") or ""
        if e.get("type") == "dir":
            stats.dirs += 1
        else:
            stats.files += 1
            _, x = os.path.splitext(path)
            if x:
                ext[x.lower()] = ext.get(x.lower(), 0) + 1
            if TEST_PATH.search(path):
                stats.test_paths += 1
        if "/" not in path:
            stats.root_entries.append(path)
        if path == ".sourcecraft" or path.startswith(".sourcecraft/"):
            stats.has_sourcecraft_dir = True
            if path != ".sourcecraft" and e.get("type") != "dir":
                stats.sourcecraft_files.append(path.split("/", 1)[1])
    stats.top_extensions = dict(sorted(ext.items(), key=lambda kv: -kv[1])[:15])
    ctx.extra["tree_paths"] = {e.get("path") for e in entries if e.get("type") != "dir"}
    ctx.extra["tree_truncated"] = truncated
    facts = [fact("tree.files", stats.files, "tree", ctx.url()), fact("tree.sourcecraft_files", stats.sourcecraft_files, "tree", ctx.url("/.sourcecraft"))]
    return CollectorResult("tree", SourceStatus.PARTIAL if truncated else SourceStatus.OK, stats,
                           completeness=0.7 if truncated else 1.0, note="дерево усечено" if truncated else "", facts=facts)
