# Copyright (c) 2026 - Endless
#
# This file is part of Azafea
#
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

import gzip
import hashlib
import time

import pytest

from azafea_lambdas import metrics_proxy

from .conftest import alb_event


def sha512(data: bytes) -> str:
    return hashlib.sha512(data).hexdigest()


@pytest.mark.parametrize('version', ['2', '3'])
def test_put_metrics(fake_queue, version):
    body = b'\x00\x01some gvariant bytes'
    before = time.time_ns() // 1000

    response = metrics_proxy.handler(alb_event('PUT', f'/{version}/{sha512(body)}', body), None)

    after = time.time_ns() // 1000
    assert response['statusCode'] == 200
    assert response['body'] == 'OK'

    [record] = fake_queue.lists[f'metrics-{version}']
    assert record[8:] == body
    assert before <= int.from_bytes(record[:8], 'little') <= after


def test_put_metrics_gzip(fake_queue):
    body = b'some gvariant bytes' * 100

    response = metrics_proxy.handler(alb_event(
        'PUT', f'/2/{sha512(body)}', gzip.compress(body),
        headers={'X-Endless-Content-Encoding': 'gzip'}), None)

    assert response['statusCode'] == 200
    assert fake_queue.lists['metrics-2'][0][8:] == body


@pytest.mark.parametrize('version', ['0', '1'])
def test_put_old_metrics_ignored(fake_queue, version):
    body = b'old'
    response = metrics_proxy.handler(alb_event('PUT', f'/{version}/{sha512(body)}', body), None)

    assert response['statusCode'] == 200
    assert fake_queue.lists == {}


def test_hash_mismatch(fake_queue):
    response = metrics_proxy.handler(alb_event('PUT', f'/2/{sha512(b"other")}', b'body'), None)

    assert response['statusCode'] == 400
    assert response['body'].startswith('SHA512 mismatch')
    assert fake_queue.lists == {}


def test_empty_body(fake_queue):
    response = metrics_proxy.handler(alb_event('PUT', f'/2/{sha512(b"")}', b''), None)

    assert response['statusCode'] == 400
    assert response['body'] == 'Invalid request: empty body'


def test_unknown_encoding(fake_queue):
    body = b'body'
    response = metrics_proxy.handler(alb_event(
        'PUT', f'/2/{sha512(body)}', body, headers={'x-endless-content-encoding': 'br'}), None)

    assert response['statusCode'] == 400
    assert response['body'] == 'Unknown request encoding: br'


def test_invalid_gzip(fake_queue):
    response = metrics_proxy.handler(alb_event(
        'PUT', f'/2/{sha512(b"x")}', b'not gzip', headers={'x-endless-content-encoding': 'gzip'}),
        None)

    assert response['statusCode'] == 400
    assert response['body'].startswith('Invalid gzip body')


def test_truncated_gzip(fake_queue):
    body = b'x' * 1000
    response = metrics_proxy.handler(alb_event(
        'PUT', f'/2/{sha512(body)}', gzip.compress(body)[:-10],
        headers={'x-endless-content-encoding': 'gzip'}), None)

    assert response['statusCode'] == 400
    assert response['body'] == 'Invalid gzip body: truncated'


def test_gzip_too_large(fake_queue, monkeypatch):
    monkeypatch.setattr(metrics_proxy, 'MAX_BODY_SIZE', 100)
    body = b'x' * 1000
    response = metrics_proxy.handler(alb_event(
        'PUT', f'/2/{sha512(body)}', gzip.compress(body),
        headers={'x-endless-content-encoding': 'gzip'}), None)

    assert response['statusCode'] == 400
    assert response['body'] == 'Invalid request: body too large'


def test_text_body(fake_queue):
    # The load balancer only base64-encodes bodies it considers binary
    body = b'plain text body'
    response = metrics_proxy.handler(
        alb_event('PUT', f'/3/{sha512(body)}', body, base64_body=False), None)

    assert response['statusCode'] == 200
    assert fake_queue.lists['metrics-3'][0][8:] == body


@pytest.mark.parametrize('method', ['GET', 'HEAD'])
def test_compat_get(fake_queue, method):
    response = metrics_proxy.handler(alb_event(method, '/anything'), None)

    assert response['statusCode'] == 200
    assert 'OK' in response['body']


def test_compat_post(fake_queue):
    response = metrics_proxy.handler(alb_event('POST', '/anything', b'ignored'), None)

    assert response['statusCode'] == 200
    assert fake_queue.lists == {}


@pytest.mark.parametrize('method,path', [
    ('PUT', '/4/' + 'a' * 128),
    ('PUT', '/2/' + 'A' * 128),
    ('PUT', '/2/abc'),
    ('PUT', '/2/' + 'a' * 128 + '/extra'),
    ('DELETE', '/2/' + 'a' * 128),
])
def test_method_not_allowed(fake_queue, method, path):
    response = metrics_proxy.handler(alb_event(method, path, b'body'), None)

    assert response['statusCode'] == 405


def test_redis_failure_is_an_error(fake_queue):
    fake_queue.fail = True
    body = b'body'

    with pytest.raises(ConnectionError):
        metrics_proxy.handler(alb_event('PUT', f'/2/{sha512(body)}', body), None)
