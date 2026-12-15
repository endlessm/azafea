# Copyright (c) 2026 - Endless
#
# This file is part of Azafea
#
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""The Redis lists Azafea reads its records from."""

import logging
import os
from typing import Optional, Protocol

import redis

log = logging.getLogger(__name__)


class Queue(Protocol):
    def lpush(self, name: str, value: bytes) -> None: ...  # pragma: no cover

    def ping(self) -> None: ...  # pragma: no cover


class RedisQueue:
    """A Redis connection kept across invocations of a warm Lambda environment."""

    def __init__(self) -> None:
        self._client: Optional[redis.Redis] = None

    def _connect(self) -> redis.Redis:
        if self._client is None:
            self._client = redis.Redis(
                host=os.environ['REDIS_HOST'],
                port=int(os.environ.get('REDIS_PORT', '6379')),
                password=os.environ.get('REDIS_PASSWORD') or None,
                ssl=os.environ.get('REDIS_SSL', 'false').lower() in ('1', 'true'),
                socket_connect_timeout=5,
                socket_timeout=5,
                health_check_interval=30,
            )
        return self._client

    def _reset(self) -> None:
        # After an ElastiCache failover the old primary answers READONLY: drop
        # the connections so the next call resolves the primary endpoint again.
        if self._client is not None:
            self._client.close()
            self._client = None

    def lpush(self, name: str, value: bytes) -> None:
        try:
            self._connect().lpush(name, value)
        except (redis.ReadOnlyError, redis.ConnectionError):
            self._reset()
            raise

    def ping(self) -> None:
        try:
            self._connect().ping()
        except (redis.ReadOnlyError, redis.ConnectionError):
            self._reset()
            raise


_queue: Optional[Queue] = None


def get_queue() -> Queue:
    global _queue
    if _queue is None:
        _queue = RedisQueue()
    return _queue


def set_queue(queue: Optional[Queue]) -> None:
    """Replace the queue, for tests."""
    global _queue
    _queue = queue
