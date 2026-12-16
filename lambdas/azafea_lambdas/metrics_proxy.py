# Copyright (c) 2026 - Endless
#
# This file is part of Azafea
#
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Receive metrics requests from Endless OS and queue them for Azafea.

This replaces azafea-metrics-proxy, and answers the same requests:

* ``PUT /3/<sha512>``: the body (optionally gzipped, as announced by the
  ``X-Endless-Content-Encoding`` header) must match the SHA-512 in the path. It
  is pushed onto the ``metrics-3`` list, prefixed with the time it was
  received as a little-endian 64-bit timestamp in microseconds.
* ``PUT /{0,1,2}/<sha512>``: older formats, accepted and dropped so clients
  stop retrying.
* any ``GET`` or ``POST``: a static OK, for old clients and health checks.
"""

import hashlib
import logging
import os
import re
import time
from typing import Any, Mapping
import zlib

from .alb import Request, Response, response
from .queue import get_queue

log = logging.getLogger(__name__)
log.setLevel(os.environ.get('LOG_LEVEL', 'INFO'))

METRICS_PATH = re.compile(r'/(?P<version>[0-3])/(?P<hash>[0-9a-f]{128})')

# Larger than any real request; stops a small gzip body expanding without bound.
MAX_BODY_SIZE = 32 * 1024 * 1024

COMPAT_HTML = '<html>\n<body>\nOK\n</body>\n</html>\n'


class BadRequest(Exception):
    pass


def received_timestamp() -> bytes:
    return (time.time_ns() // 1000).to_bytes(8, 'little')


def gunzip(data: bytes) -> bytes:
    decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        body = decompressor.decompress(data, MAX_BODY_SIZE + 1)
    except zlib.error as e:
        raise BadRequest(f'Invalid gzip body: {e}')

    if len(body) > MAX_BODY_SIZE:
        raise BadRequest('Invalid request: body too large')

    if not decompressor.eof:
        raise BadRequest('Invalid gzip body: truncated')

    return body


def put_metrics(request: Request, version: str, provided_hash: str) -> Response:
    if version in ('0', '1', '2'):
        # Return OK so clients don't retry forever
        return response(200, 'OK')

    body = request.body
    encoding = request.headers.get('x-endless-content-encoding')

    if encoding == 'gzip':
        body = gunzip(body)
    elif encoding is not None:
        raise BadRequest(f'Unknown request encoding: {encoding}')

    if not body:
        raise BadRequest('Invalid request: empty body')

    computed_hash = hashlib.sha512(body).hexdigest()
    if computed_hash != provided_hash:
        raise BadRequest(f'SHA512 mismatch: expected {provided_hash} but got {computed_hash}')

    get_queue().lpush(f'metrics-{version}', received_timestamp() + body)
    log.debug('Queued metrics request version %s (%d bytes)', version, len(body))

    return response(200, 'OK')


def handler(event: Mapping[str, Any], context: Any) -> Response:
    request = Request.from_event(event)

    if request.method in ('GET', 'HEAD'):
        return response(200, COMPAT_HTML, 'text/html; charset=utf-8')

    if request.method == 'POST':
        return response(200)

    match = METRICS_PATH.fullmatch(request.path)
    if request.method != 'PUT' or match is None:
        return response(405, '405: Method Not Allowed')

    try:
        return put_metrics(request, match['version'], match['hash'])
    except BadRequest as e:
        log.info('Rejected metrics request: %s', e)
        return response(400, str(e))
