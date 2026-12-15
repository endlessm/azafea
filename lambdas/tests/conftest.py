# Copyright (c) 2026 - Endless
#
# This file is part of Azafea
#
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

import base64
import json
from typing import Any, Optional

import pytest

from azafea_lambdas import queue


class FakeQueue:
    def __init__(self) -> None:
        self.lists: dict[str, list[bytes]] = {}
        self.fail = False

    def lpush(self, name: str, value: bytes) -> None:
        if self.fail:
            raise ConnectionError('Redis is down')
        self.lists.setdefault(name, []).insert(0, value)

    def ping(self) -> None:
        if self.fail:
            raise ConnectionError('Redis is down')


@pytest.fixture
def fake_queue():
    q = FakeQueue()
    queue.set_queue(q)
    yield q
    queue.set_queue(None)


def alb_event(method: str, path: str, body: bytes = b'',
              headers: Optional[dict[str, str]] = None, base64_body: bool = True) -> dict[str, Any]:
    """An event as an Application Load Balancer sends it to a Lambda target."""
    return {
        'requestContext': {'elb': {'targetGroupArn': 'arn:aws:elasticloadbalancing:test'}},
        'httpMethod': method,
        'path': path,
        'queryStringParameters': {},
        'headers': headers or {},
        'body': base64.b64encode(body).decode('ascii') if base64_body else body.decode('utf-8'),
        'isBase64Encoded': base64_body,
    }


def json_body(response: dict[str, Any]) -> Any:
    return json.loads(response['body'])
