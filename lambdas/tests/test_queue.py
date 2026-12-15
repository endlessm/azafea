# Copyright (c) 2026 - Endless
#
# This file is part of Azafea
#
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

import uuid

import pytest
import redis

from azafea_lambdas import queue


class FakeRedis:
    instances: list['FakeRedis'] = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.error = None
        self.closed = False
        self.pushed = []
        FakeRedis.instances.append(self)

    def lpush(self, name, value):
        if self.error:
            raise self.error
        self.pushed.append((name, value))

    def ping(self):
        if self.error:
            raise self.error

    def close(self):
        self.closed = True


@pytest.fixture
def fake_redis(monkeypatch):
    FakeRedis.instances = []
    monkeypatch.setattr(redis, 'Redis', FakeRedis)
    monkeypatch.setenv('REDIS_HOST', 'redis.example')
    monkeypatch.setenv('REDIS_PORT', '6380')
    monkeypatch.setenv('REDIS_PASSWORD', 'secret')
    monkeypatch.setenv('REDIS_SSL', 'true')
    return FakeRedis


def test_connection_reused(fake_redis):
    q = queue.RedisQueue()
    q.lpush('a', b'1')
    q.ping()
    q.lpush('a', b'2')

    [client] = fake_redis.instances
    assert client.pushed == [('a', b'1'), ('a', b'2')]
    assert client.kwargs['host'] == 'redis.example'
    assert client.kwargs['port'] == 6380
    assert client.kwargs['password'] == 'secret'
    assert client.kwargs['ssl'] is True


@pytest.mark.parametrize('method,args', [('lpush', ('a', b'1')), ('ping', ())])
@pytest.mark.parametrize('error', [redis.ReadOnlyError('READONLY'), redis.ConnectionError('gone')])
def test_reconnect_after_failover(fake_redis, method, args, error):
    q = queue.RedisQueue()
    q.ping()
    fake_redis.instances[0].error = error

    with pytest.raises(type(error)):
        getattr(q, method)(*args)

    assert fake_redis.instances[0].closed

    q.lpush('a', b'2')
    assert len(fake_redis.instances) == 2
    assert fake_redis.instances[1].pushed == [('a', b'2')]


def test_get_queue_default(monkeypatch):
    queue.set_queue(None)
    assert isinstance(queue.get_queue(), queue.RedisQueue)
    queue.set_queue(None)


@pytest.mark.integration
def test_real_redis():
    name = f'azafea-lambdas-test-{uuid.uuid4()}'
    q = queue.RedisQueue()
    q.ping()
    q.lpush(name, b'record')

    client = q._connect()
    try:
        assert client.lrange(name, 0, -1) == [b'record']
    finally:
        client.delete(name)
