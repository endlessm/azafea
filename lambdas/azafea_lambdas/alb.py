# Copyright (c) 2026 - Endless
#
# This file is part of Azafea
#
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Requests and responses for Lambda functions behind an Application Load Balancer."""

import base64
from dataclasses import dataclass
from http import HTTPStatus
import json
from typing import Any, Mapping


@dataclass
class Request:
    method: str
    path: str
    # Header names are lower-cased
    headers: dict[str, str]
    body: bytes

    @classmethod
    def from_event(cls, event: Mapping[str, Any]) -> 'Request':
        headers = {k.lower(): v for k, v in (event.get('headers') or {}).items()}

        body = event.get('body') or ''
        if event.get('isBase64Encoded'):
            data = base64.b64decode(body)
        else:
            data = body.encode('utf-8')

        return cls(
            method=(event.get('httpMethod') or 'GET').upper(),
            path=event.get('path') or '/',
            headers=headers,
            body=data,
        )


Response = dict[str, Any]


def response(status: int, body: str = '',
             content_type: str = 'text/plain; charset=utf-8') -> Response:
    return {
        'statusCode': status,
        'statusDescription': f'{status} {HTTPStatus(status).phrase}',
        'headers': {'Content-Type': content_type},
        'isBase64Encoded': False,
        'body': body,
    }


def json_response(status: int, obj: Any) -> Response:
    body = json.dumps(obj, separators=(',', ':'))
    return response(status, body, 'application/json; charset=utf-8')
