"""Планировщик: discovery всего каталога и пересчёт по tier-ам свежести (ТЗ, раздел 11)."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from apscheduler.schedulers.blocking import BlockingScheduler
from sqlalchemy import or_, select

from repohealth.config import get_settings
from repohealth.db import models as m
from repohealth.db.session import session_scope
from repohealth.logging import configure_logging, get_logger
from repohealth.queueing import active_claim_filter, claim, mark_dispatched, pending_count, recover_dispatches
from repohealth.screening import is_heavy

log = get_logger(__name__)


def enqueue_due(batch: int = 500) -> int:
    """Ставит в очередь репозитории, у которых истёк интервал по их tier-у."""
    from repohealth.worker.tasks import analyze_repo, analyze_repo_heavy

    s = get_settings()
    now = datetime.now(UTC)
    intervals = {"hot": timedelta(hours=s.tier_hot_hours), "warm": timedelta(hours=s.tier_warm_hours), "cold": timedelta(hours=s.tier_cold_hours),
                 "no_signal": timedelta(hours=s.tier_cold_hours), "empty": timedelta(hours=s.tier_cold_hours * 2)}
    enqueued = 0
    with session_scope() as session:
        pending = {"default": pending_count(session, "default"), "heavy": pending_count(session, "heavy")}
        capacities = {"default": s.max_pending_default, "heavy": s.max_pending_heavy}
        due_by_tier: dict[str, list[m.Repository]] = {}
        for tier, interval in intervals.items():
            due_by_tier[tier] = session.scalars(
                select(m.Repository).where(m.Repository.is_active.is_(True), m.Repository.visibility == "public", m.Repository.tier == tier,
                                           active_claim_filter(now),
                                           or_(m.Repository.last_analyzed_at.is_(None),
                                               m.Repository.last_analyzed_at < now - interval,
                                               m.Repository.last_updated > m.Repository.last_analyzed_at))
                .order_by(m.Repository.last_analyzed_at.asc().nullsfirst()).limit(batch)
            ).all()
        # A small queue must not be filled entirely by the first tier.
        for offset in range(batch):
            for tier in intervals:
                if offset >= len(due_by_tier[tier]):
                    continue
                r = due_by_tier[tier][offset]
                heavy = is_heavy(r)
                queue = "heavy" if heavy else "default"
                if pending[queue] >= capacities[queue] or not claim(session, r.id, queue, now, trigger="schedule"):
                    continue
                session.commit()
                try:
                    (analyze_repo_heavy if heavy else analyze_repo).send(r.org_slug, r.slug, "schedule")
                    mark_dispatched(session, r.id)
                    session.commit()
                    enqueued += 1
                    pending[queue] += 1
                except Exception:  # noqa: BLE001
                    session.rollback()
                    # The reservation and delivery record were committed before send.
                    # Recovery can retry even if the broker accepted the message and
                    # the acknowledgement was lost here.
                    pending[queue] += 1
                    log.exception("scheduler.enqueue_failed", repo=f"{r.org_slug}/{r.slug}", heavy=heavy)
            if all(pending[queue] >= capacities[queue] for queue in capacities):
                break
    log.info("scheduler.enqueued", count=enqueued)
    return enqueued


def run_discovery() -> None:
    from repohealth.worker.tasks import discover_catalog_task

    try:
        discover_catalog_task.send()
        log.info("scheduler.discovery_sent")
    except Exception:  # noqa: BLE001
        log.exception("scheduler.discovery_send_failed")


def run_screening() -> None:
    from repohealth.worker.tasks import screen_catalog_task

    s = get_settings()
    try:
        screen_catalog_task.send(s.screening_batch, s.screening_per_tier, s.screening_min_confidence)
        log.info("scheduler.screening_sent", limit=s.screening_batch, per_tier=s.screening_per_tier)
    except Exception:  # noqa: BLE001
        log.exception("scheduler.screening_send_failed", limit=s.screening_batch, per_tier=s.screening_per_tier)


def run_rank_refresh() -> None:
    from repohealth.history import refresh_ranks

    refresh_ranks()


def run_recovery() -> None:
    try:
        delivered = recover_dispatches()
        from repohealth.webhooks import recover_webhook_pushes

        delivered += recover_webhook_pushes()
        if delivered:
            log.info("scheduler.recovered_dispatches", count=delivered)
    except Exception:  # noqa: BLE001
        log.exception("scheduler.recovery_failed")


def main() -> None:
    configure_logging()
    s = get_settings()
    sched = BlockingScheduler(timezone="UTC")
    sched.add_job(run_discovery, "interval", hours=s.discovery_hours, id="discovery", next_run_time=datetime.now(UTC))
    sched.add_job(run_screening, "interval", minutes=s.screening_minutes, id="screening", next_run_time=datetime.now(UTC) + timedelta(minutes=1))
    sched.add_job(enqueue_due, "interval", minutes=30, id="tiers", next_run_time=datetime.now(UTC) + timedelta(minutes=2))
    sched.add_job(run_recovery, "interval", minutes=1, id="delivery_recovery", next_run_time=datetime.now(UTC) + timedelta(seconds=30))
    sched.add_job(run_rank_refresh, "cron", hour=0, minute=10, id="ranks")
    log.info("scheduler.start", discovery_hours=s.discovery_hours, screening_minutes=s.screening_minutes, tier_minutes=30, ranks="00:10 UTC")
    sched.start()


if __name__ == "__main__":
    main()
