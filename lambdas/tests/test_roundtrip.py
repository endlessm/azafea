# Copyright (c) 2026 - Endless
#
# This file is part of Azafea
#
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Check that Azafea's event processors accept the records the functions queue.

These need Azafea and its dependencies (PyGObject, SQLAlchemy), so they run in
the Azafea image and are skipped elsewhere.
"""

from datetime import datetime, timedelta, timezone
import hashlib

import pytest

from azafea_lambdas import metrics_proxy

from .conftest import alb_event
from .test_activation import ACTIVATION, GEO, PING, put

pytest.importorskip('gi')
pytest.importorskip('azafea')


def test_activation(fake_queue):
    from azafea.event_processors.endless.activation.v1.handler import Activation

    assert put('/v1/activate', ACTIVATION, GEO)['statusCode'] == 200

    parsed = Activation.from_serialized(fake_queue.lists['activation-1'][0])
    assert parsed.release == ACTIVATION['release']
    assert parsed.country == 'BR'
    assert parsed.latitude == -23.5
    assert parsed.longitude == -46.5


def test_ping(fake_queue):
    from azafea.event_processors.endless.ping.v1.handler import Ping

    assert put('/v1/ping', PING, GEO)['statusCode'] == 200

    record = fake_queue.lists['ping-1'][0]
    parsed = Ping.from_serialized(record)
    assert parsed.count == PING['count']
    assert parsed.country == 'BR'
    assert parsed.release == PING['release']
    assert parsed.metrics_environment == PING['metrics_environment']


def test_metrics_v3(fake_queue):
    from gi.repository import GLib

    from azafea.event_processors.endless.metrics.v3.model import parse_record

    now = datetime.now(tz=timezone.utc)
    request = GLib.Variant('(xxsa{ss}ya(aysxmv)a(ayssumv))', (
        2000000, int(now.timestamp() * 1000000000), 'image_id', {}, 2, [], []))
    body = request.get_data_as_bytes().get_data()

    response = metrics_proxy.handler(
        alb_event('PUT', f'/3/{hashlib.sha512(body).hexdigest()}', body), None)
    assert response['statusCode'] == 200

    parsed, channel = parse_record(fake_queue.lists['metrics-3'][0])
    assert parsed.relative_timestamp == 2000000
    assert channel.image_id == 'image_id'
    received_at = datetime.fromtimestamp(parsed.received_at / 1e6, tz=timezone.utc)
    assert abs(received_at - datetime.now(tz=timezone.utc)) < timedelta(minutes=1)
