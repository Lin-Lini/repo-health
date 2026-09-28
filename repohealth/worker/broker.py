from __future__ import annotations

import dramatiq
from dramatiq.brokers.redis import RedisBroker
from dramatiq.middleware import AgeLimit, Callbacks, Pipelines, Retries, TimeLimit

from repohealth.config import get_settings
from repohealth.logging import configure_logging


def setup_broker() -> RedisBroker:
    configure_logging()
    broker = RedisBroker(url=get_settings().redis_url, middleware=[
        AgeLimit(max_age=6 * 3600 * 1000), TimeLimit(time_limit=45 * 60 * 1000), Callbacks(), Pipelines(), Retries(max_retries=2, min_backoff=30_000),
    ])
    dramatiq.set_broker(broker)
    return broker
