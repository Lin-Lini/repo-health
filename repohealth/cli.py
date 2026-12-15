"""CLI: python -m repohealth <команда>."""
from __future__ import annotations

import argparse
import json
import sys

from repohealth.logging import configure_logging


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    p = argparse.ArgumentParser(prog="repohealth")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init-db", help="создать схему БД")
    d = sub.add_parser("discover", help="обход каталога публичных репозиториев")
    d.add_argument("--limit", type=int, default=None)
    d.add_argument("--enqueue", action="store_true", help="ставить изменившиеся репо в очередь воркеров")
    a = sub.add_parser("analyze", help="анализ одного репозитория: org/slug")
    a.add_argument("repo")
    a.add_argument("--full", action="store_true", help="полный анализ даже без сигналов")
    r = sub.add_parser("rescore", help="пересчитать Score по сохранённым снапшотам (без повторного сбора)")
    r.add_argument("repo", nargs="?", help="org/slug; без аргумента — все репозитории с текущим снапшотом")
    sc = sub.add_parser("score", help="посчитать Score по снапшоту из БД и вывести JSON: org/slug")
    sc.add_argument("repo")
    rep = sub.add_parser("report", help="сформировать отчёт: org/slug")
    rep.add_argument("repo")
    rep.add_argument("--format", choices=["md", "html", "pdf"], default="md")
    rep.add_argument("--out", default=None)
    enq = sub.add_parser("enqueue", help="поставить репозитории в очередь анализа")
    enq.add_argument("--limit", type=int, default=100)
    enq.add_argument("--tier", default="hot,warm", help="через запятую: hot,warm,cold,no_signal,empty")
    enq.add_argument("--only-new", action="store_true", help="только те, что ещё не анализировались")
    scr = sub.add_parser("screen", help="сбалансированно прошерстить каталог и поставить кандидатов в очередь")
    scr.add_argument("--limit", type=int, default=200)
    scr.add_argument("--per-tier", type=int, default=40)
    scr.add_argument("--min-confidence", type=float, default=0.6)
    scr.add_argument("--dry-run", action="store_true", help="показать кандидатов без постановки в очередь")
    sub.add_parser("refresh-ranks", help="проставить места в рейтинге в истории за сегодня")
    doc = sub.add_parser("doctor", help="проверить готовность окружения к запуску и развёртыванию")
    doc.add_argument("--production", action="store_true", help="строгий режим для публичного сервера")
    doc.add_argument("--network", action="store_true", help="проверить SourceCraft API реальным запросом")
    doc.add_argument("--json", action="store_true", help="вывести машинно-читаемый JSON")
    cli_probe = sub.add_parser("verify-cli", help="проверить доступ к репозиторию через SourceCraft CLI")
    cli_probe.add_argument("repo", help="публичный или доступный оператору репозиторий org/slug")
    s = sub.add_parser("snapshot", help="собрать снапшот без записи в БД и вывести JSON")
    s.add_argument("repo")
    s.add_argument("--full", action="store_true")
    args = p.parse_args(argv)

    if args.cmd == "init-db":
        from repohealth.db.session import init_db

        init_db()
        print("схема создана")
        return 0
    if args.cmd == "discover":
        from repohealth.pipeline import discover_catalog

        enqueue = None
        if args.enqueue:
            from repohealth.worker.tasks import analyze_repo

            enqueue = lambda org, slug: analyze_repo.send(org, slug, "discovery")  # noqa: E731
        print(json.dumps(discover_catalog(limit=args.limit, enqueue=enqueue), ensure_ascii=False))
        return 0
    if args.cmd == "enqueue":
        from sqlalchemy import select

        from repohealth.db import models as m
        from repohealth.db.session import session_scope
        from repohealth.worker.tasks import analyze_repo, analyze_repo_heavy

        tiers = [x.strip() for x in args.tier.split(",") if x.strip()]
        sent = 0
        with session_scope() as session:
            stmt = select(m.Repository).where(m.Repository.is_active.is_(True), m.Repository.tier.in_(tiers))
            if args.only_new:
                stmt = stmt.where(m.Repository.last_analyzed_at.is_(None))
            stmt = stmt.order_by(m.Repository.rating_value.desc(), m.Repository.last_updated.desc().nullslast()).limit(args.limit)
            for repo in session.scalars(stmt):
                heavy = (repo.counters or {}).get("branches", 0) >= 100
                (analyze_repo_heavy if heavy else analyze_repo).send(repo.org_slug, repo.slug, "cli")
                sent += 1
        print(json.dumps({"enqueued": sent, "tiers": tiers}, ensure_ascii=False))
        return 0
    if args.cmd == "screen":
        from repohealth.db.session import session_scope
        from repohealth.screening import enqueue_screening
        from repohealth.worker.tasks import analyze_repo, analyze_repo_heavy

        with session_scope() as session:
            out = enqueue_screening(
                session,
                enqueue=lambda org, slug: analyze_repo.send(org, slug, "screening"),
                enqueue_heavy=lambda org, slug: analyze_repo_heavy.send(org, slug, "screening"),
                limit=args.limit,
                per_tier=args.per_tier,
                min_confidence=args.min_confidence,
                dry_run=args.dry_run,
            )
        print(json.dumps(out, ensure_ascii=False))
        return 0
    if args.cmd == "refresh-ranks":
        from repohealth.history import refresh_ranks

        print(json.dumps({"ranked": refresh_ranks()}, ensure_ascii=False))
        return 0
    if args.cmd == "doctor":
        from repohealth.doctor import format_doctor, run_doctor

        out = run_doctor(production=args.production, network=args.network)
        print(json.dumps(out, ensure_ascii=False, indent=1) if args.json else format_doctor(out))
        return 0 if out["status"] != "fail" else 2
    if args.cmd == "verify-cli":
        from repohealth.sourcecraft.cli_probe import probe_cli

        try:
            result = probe_cli(args.repo)
        except ValueError as exc:
            p.error(str(exc))
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result["status"] == "ok" else 2
    if args.cmd == "rescore":
        from repohealth.history import refresh_ranks
        from repohealth.rescore import rescore_all, rescore_repo

        if args.repo:
            org, slug = args.repo.split("/", 1)
            result = rescore_repo(org, slug)
        else:
            result = rescore_all()
        result["ranked"] = refresh_ranks()
        print(json.dumps(result, ensure_ascii=False, default=str))
        return 2 if result.get("error") or result.get("failed") else 0
    if args.cmd == "report":
        org, slug = _repo_arg(p, args)
        from repohealth.db.session import session_scope
        from repohealth.reports.store import get_or_build
        from repohealth.views import build_repo_view

        with session_scope() as session:
            view = build_repo_view(session, org, slug)
        if view is None:
            print("репозиторий не найден", file=sys.stderr)
            return 1
        data, path = get_or_build(view, args.format)
        if args.out:
            open(args.out, "wb").write(data)
            print(args.out)
        else:
            print(path)
        return 0
    if args.cmd == "score":
        org, slug = _repo_arg(p, args)
        from repohealth.rescore import score_from_db

        print(json.dumps(score_from_db(org, slug), ensure_ascii=False, default=str, indent=1))
        return 0
    if args.cmd == "analyze":
        org, slug = _repo_arg(p, args)
        from repohealth.pipeline import analyze_repository

        out = analyze_repository(org, slug, trigger="cli", force_full=args.full)
        print(json.dumps(out.__dict__, ensure_ascii=False, default=str, indent=1))
        return 0
    if args.cmd == "snapshot":
        org, slug = _repo_arg(p, args)
        from repohealth.collectors.repo_meta import parse_repo
        from repohealth.config import get_settings
        from repohealth.pipeline import _head_sha, build_snapshot, decide_kind
        from repohealth.runtime_settings import sourcecraft_service_token
        from repohealth.sourcecraft.client import SourceCraftClient

        st = get_settings()
        token = sourcecraft_service_token(settings=st)
        with SourceCraftClient(token, st.sc_api_base, st.sc_rate_limit_rps,
                               st.sc_timeout_s, st.sc_max_retries, None, st.redis_url) as client:
            meta = parse_repo(client.repo(org, slug))
            meta.head_sha = _head_sha(client, meta)
            snap = build_snapshot(client, meta, decide_kind(meta, args.full), st, git_token=token)
            print(f"# api requests: {client.stats.requests}, retries: {client.stats.retries}", file=sys.stderr)
        print(json.dumps(snap.model_dump(mode="json"), ensure_ascii=False, indent=1))
        print(f"# content_hash: {snap.content_hash()}", file=sys.stderr)
        return 0
    return 1


def _repo_arg(parser: argparse.ArgumentParser, args: argparse.Namespace) -> tuple[str, str]:
    value = getattr(args, "repo", None)
    if not value or "/" not in value:
        parser.error("ожидается репозиторий в формате org/slug")
    org, slug = value.split("/", 1)
    if not org or not slug:
        parser.error("ожидается репозиторий в формате org/slug")
    return org, slug


if __name__ == "__main__":
    raise SystemExit(main())
