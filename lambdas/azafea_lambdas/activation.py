# Copyright (c) 2026 - Endless
#
# This file is part of Azafea
#
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Receive activations and pings from Endless OS and queue them for Azafea.

This replaces eos-activation-server, and answers the same requests:

* ``PUT /v1/activate``: a JSON activation, pushed onto ``activation-1``;
* ``PUT /v1/ping``: a JSON ping, pushed onto ``ping-1``;
* ``GET /health``: checks Redis.

The country, and the latitude and longitude rounded to a 1° cell for
activations, come from the CloudFront viewer location headers, so the
function must be behind CloudFront to record them.
"""

from datetime import datetime, timezone
import json
import logging
import math
import os
from typing import Any, Mapping, Optional
from urllib.parse import parse_qsl

from .alb import Request, Response, json_response, response
from .queue import get_queue

log = logging.getLogger(__name__)
log.setLevel(os.environ.get('LOG_LEVEL', 'INFO'))

# Property name → (type, minimum, maximum). Other properties are passed through.
Schema = dict[str, tuple[type, Optional[int], Optional[int]]]

COMMON_SCHEMA: Schema = {
    'image': (str, None, None),
    'vendor': (str, None, None),
    'product': (str, None, None),
    'release': (str, None, None),
    'dualboot': (bool, None, None),
}
ACTIVATION_SCHEMA: Schema = {
    **COMMON_SCHEMA,
    'serial': (str, None, None),
    'live': (bool, None, None),
    'mac_hash': (int, 0, 2**32 - 1),
}
PING_SCHEMA: Schema = {
    **COMMON_SCHEMA,
    'count': (int, 0, None),
    'metrics_enabled': (bool, None, None),
    'metrics_environment': (str, None, None),
}
REQUIRED = ('image', 'vendor', 'product', 'release')


class BadRequest(Exception):
    pass


def is_valid(value: Any, kind: type, minimum: Optional[int], maximum: Optional[int]) -> bool:
    if kind is int:
        # JSON has no separate integer type: accept 3.0, refuse true
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return False
        if isinstance(value, float) and not value.is_integer():
            return False
        if minimum is not None and value < minimum:
            return False
        if maximum is not None and value > maximum:
            return False
        return True

    return isinstance(value, kind)


def validate(record: Any, schema: Schema) -> dict[str, Any]:
    if not isinstance(record, dict):
        raise BadRequest('Request failed schema validation')

    for name in REQUIRED:
        if name not in record:
            raise BadRequest('Request failed schema validation')

    for name, (kind, minimum, maximum) in schema.items():
        if name in record and not is_valid(record[name], kind, minimum, maximum):
            raise BadRequest('Request failed schema validation')

    return record


def parse_body(request: Request) -> Any:
    content_type = request.headers.get('content-type', '').split(';')[0].strip().lower()

    if content_type == 'application/json':
        try:
            return json.loads(request.body)
        except ValueError:
            raise BadRequest('Invalid JSON')

    if content_type == 'application/x-www-form-urlencoded':
        return dict(parse_qsl(request.body.decode('utf-8', errors='replace')))

    # Like the old server, an unparsed body is empty and fails validation
    return {}


def accepts_json(request: Request) -> bool:
    accept = request.headers.get('accept')
    if not accept:
        return True

    for media_range in accept.split(','):
        media_type, *params = (part.strip() for part in media_range.split(';'))
        if media_type.lower() in ('application/json', 'application/*', '*/*'):
            if not any(p.replace(' ', '') in ('q=0', 'q=0.0', 'q=0.00', 'q=0.000')
                       for p in params):
                return True

    return False


def created_at() -> str:
    # The format of JavaScript's Date.toISOString()
    return datetime.now(tz=timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def cell_centre(value: str, limit: float) -> Optional[float]:
    try:
        coordinate = float(value)
    except ValueError:
        return None
    return min(math.floor(coordinate) + 0.5, limit)


def add_location(request: Request, record: dict[str, Any], coordinates: bool) -> None:
    country = request.headers.get('cloudfront-viewer-country')
    if not country:
        return

    record['country'] = country

    if coordinates:
        latitude = cell_centre(request.headers.get('cloudfront-viewer-latitude', ''), 89.5)
        longitude = cell_centre(request.headers.get('cloudfront-viewer-longitude', ''), 179.5)
        if latitude is not None and longitude is not None:
            record['latitude'] = latitude
            record['longitude'] = longitude


def queue_record(request: Request, schema: Schema, queue: str, coordinates: bool) -> Response:
    if not accepts_json(request):
        return response(406, 'Not Acceptable')

    record = validate(parse_body(request), schema)
    add_location(request, record, coordinates)
    record['created_at'] = created_at()

    serialized = json.dumps(record, ensure_ascii=False, separators=(',', ':'))
    try:
        get_queue().lpush(queue, serialized.encode('utf-8'))
    except Exception:
        log.exception('Failed to queue record on %s', queue)
        return json_response(500, {'error': 'Failed to save record', 'success': False})

    log.debug('Queued on %s: %s', queue, serialized)
    return json_response(200, {'success': True})


def health() -> Response:
    try:
        get_queue().ping()
    except Exception:
        log.exception('Redis is unreachable')
        return json_response(500, {'status': 'unhealthy'})

    return json_response(200, {'status': 'ok'})


def handler(event: Mapping[str, Any], context: Any) -> Response:
    request = Request.from_event(event)
    route = (request.method, request.path)

    try:
        if route == ('PUT', '/v1/activate'):
            return queue_record(request, ACTIVATION_SCHEMA, 'activation-1', coordinates=True)

        if route == ('PUT', '/v1/ping'):
            return queue_record(request, PING_SCHEMA, 'ping-1', coordinates=False)

    except BadRequest as e:
        log.info('Rejected %s %s: %s', request.method, request.path, e)
        return json_response(400, {'error': str(e), 'success': False})

    if route in (('GET', '/health'), ('HEAD', '/health')):
        return health()

    return response(404, 'Not Found')
