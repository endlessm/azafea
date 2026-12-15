# Copyright (c) 2026 - Endless
#
# This file is part of Azafea
#
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from datetime import datetime
import json

import pytest

from azafea_lambdas import activation

from .conftest import alb_event, json_body

JSON = {'Content-Type': 'application/json'}
GEO = {
    'CloudFront-Viewer-Country': 'BR',
    'CloudFront-Viewer-Latitude': '-23.54750',
    'CloudFront-Viewer-Longitude': '-46.63610',
}
ACTIVATION = {
    'image': 'eos-eos3.7-amd64-amd64.190419-225606.base',
    'vendor': 'Endless',
    'product': 'Endless Mini',
    'release': '3.7.0',
    'serial': 'ABC123',
    'dualboot': False,
    'live': False,
    'mac_hash': 123456,
}
PING = {
    'image': 'eos-eos3.7-amd64-amd64.190419-225606.base',
    'vendor': 'Endless',
    'product': 'Endless Mini',
    'release': '3.7.0',
    'dualboot': True,
    'count': 3,
    'metrics_enabled': True,
    'metrics_environment': 'production',
}


def put(path, record, headers=None):
    body = record if isinstance(record, bytes) else json.dumps(record).encode('utf-8')
    return activation.handler(alb_event('PUT', path, body, {**JSON, **(headers or {})}), None)


def queued(fake_queue, name):
    [record] = fake_queue.lists[name]
    return json.loads(record)


def test_activate(fake_queue):
    response = put('/v1/activate', ACTIVATION, GEO)

    assert response['statusCode'] == 200
    assert json_body(response) == {'success': True}

    record = queued(fake_queue, 'activation-1')
    created_at = record.pop('created_at')
    assert record == {**ACTIVATION, 'country': 'BR', 'latitude': -23.5, 'longitude': -46.5}
    assert created_at.endswith('Z')
    datetime.fromisoformat(created_at)


def test_ping(fake_queue):
    response = put('/v1/ping', PING, GEO)

    assert response['statusCode'] == 200
    record = queued(fake_queue, 'ping-1')
    record.pop('created_at')
    # Pings get the country but no coordinates
    assert record == {**PING, 'country': 'BR'}


def test_no_location_headers(fake_queue):
    put('/v1/activate', ACTIVATION)

    record = queued(fake_queue, 'activation-1')
    assert 'country' not in record
    assert 'latitude' not in record


def test_country_without_coordinates(fake_queue):
    put('/v1/activate', ACTIVATION, {'CloudFront-Viewer-Country': 'KE'})

    record = queued(fake_queue, 'activation-1')
    assert record['country'] == 'KE'
    assert 'latitude' not in record


def test_unparseable_coordinates(fake_queue):
    put('/v1/activate', ACTIVATION, {**GEO, 'CloudFront-Viewer-Latitude': 'nowhere'})

    record = queued(fake_queue, 'activation-1')
    assert record['country'] == 'BR'
    assert 'latitude' not in record and 'longitude' not in record


@pytest.mark.parametrize('latitude,longitude,expected', [
    ('90', '180', (89.5, 179.5)),
    ('0.1', '0.9', (0.5, 0.5)),
    ('-0.1', '-179.9', (-0.5, -179.5)),
])
def test_coordinates_rounded_to_cell(fake_queue, latitude, longitude, expected):
    put('/v1/activate', ACTIVATION, {
        'CloudFront-Viewer-Country': 'US',
        'CloudFront-Viewer-Latitude': latitude,
        'CloudFront-Viewer-Longitude': longitude,
    })

    record = queued(fake_queue, 'activation-1')
    assert (record['latitude'], record['longitude']) == expected


def test_extra_properties_pass_through(fake_queue):
    put('/v1/ping', {**PING, 'something_new': 'value'})

    assert queued(fake_queue, 'ping-1')['something_new'] == 'value'


@pytest.mark.parametrize('path,record', [
    ('/v1/activate', {k: v for k, v in ACTIVATION.items() if k != 'release'}),
    ('/v1/activate', {**ACTIVATION, 'dualboot': 'yes'}),
    ('/v1/activate', {**ACTIVATION, 'mac_hash': -1}),
    ('/v1/activate', {**ACTIVATION, 'mac_hash': 2**32}),
    ('/v1/activate', {**ACTIVATION, 'mac_hash': 1.5}),
    ('/v1/activate', {**ACTIVATION, 'mac_hash': True}),
    ('/v1/activate', {**ACTIVATION, 'serial': None}),
    ('/v1/ping', {**PING, 'count': -1}),
    ('/v1/ping', {**PING, 'metrics_environment': 3}),
    ('/v1/ping', [PING]),
])
def test_invalid(fake_queue, path, record):
    response = put(path, record)

    assert response['statusCode'] == 400
    assert json_body(response) == {'error': 'Request failed schema validation', 'success': False}
    assert fake_queue.lists == {}


def test_integer_as_float_accepted(fake_queue):
    response = put('/v1/ping', {**PING, 'count': 3.0})

    assert response['statusCode'] == 200


def test_invalid_json(fake_queue):
    response = put('/v1/ping', b'{"image": ')

    assert response['statusCode'] == 400
    assert json_body(response)['error'] == 'Invalid JSON'


def test_no_content_type(fake_queue):
    response = activation.handler(
        alb_event('PUT', '/v1/ping', json.dumps(PING).encode('utf-8')), None)

    assert response['statusCode'] == 400


def test_content_type_with_charset(fake_queue):
    response = activation.handler(alb_event(
        'PUT', '/v1/ping', json.dumps(PING).encode('utf-8'),
        {'content-type': 'application/json; charset=utf-8'}), None)

    assert response['statusCode'] == 200


def test_urlencoded(fake_queue):
    body = b'image=eos&vendor=Endless&product=Mini&release=3.7.0'
    response = activation.handler(alb_event(
        'PUT', '/v1/ping', body, {'content-type': 'application/x-www-form-urlencoded'}), None)

    assert response['statusCode'] == 200
    assert queued(fake_queue, 'ping-1')['vendor'] == 'Endless'


@pytest.mark.parametrize('accept,status', [
    ('application/json', 200),
    ('*/*', 200),
    ('text/html, application/*;q=0.5', 200),
    ('text/html', 406),
    ('application/json;q=0', 406),
])
def test_accept(fake_queue, accept, status):
    response = put('/v1/ping', PING, {'Accept': accept})

    assert response['statusCode'] == status


def test_redis_failure(fake_queue):
    fake_queue.fail = True

    response = put('/v1/activate', ACTIVATION)

    assert response['statusCode'] == 500
    assert json_body(response) == {'error': 'Failed to save record', 'success': False}


def test_health(fake_queue):
    response = activation.handler(alb_event('GET', '/health'), None)

    assert response['statusCode'] == 200
    assert json_body(response) == {'status': 'ok'}


def test_health_redis_down(fake_queue):
    fake_queue.fail = True

    response = activation.handler(alb_event('GET', '/health'), None)

    assert response['statusCode'] == 500


@pytest.mark.parametrize('method,path', [
    ('GET', '/'),
    ('GET', '/v1/activate'),
    ('POST', '/v1/ping'),
    ('PUT', '/v2/ping'),
])
def test_not_found(fake_queue, method, path):
    response = activation.handler(alb_event(method, path), None)

    assert response['statusCode'] == 404
