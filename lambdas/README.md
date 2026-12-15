# Azafea Lambdas

AWS Lambda functions that receive data from Endless OS and queue it in Redis
for Azafea. They sit behind an Application Load Balancer and replace two
separate services:

| Handler | Replaces | Requests | Redis lists |
|---|---|---|---|
| `azafea_lambdas.metrics_proxy.handler` | [azafea-metrics-proxy](https://github.com/endlessm/azafea-metrics-proxy) | `PUT /{2,3}/<sha512>` | `metrics-2`, `metrics-3` |
| `azafea_lambdas.activation.handler` | [eos-activation-server](https://github.com/endlessm/eos-activation-server) | `PUT /v1/activate`, `PUT /v1/ping`, `GET /health` | `activation-1`, `ping-1` |

The records they queue are the ones Azafea's `endless` event processors read.
`tests/test_roundtrip.py` checks that, and runs with Azafea's own test suite.

## Configuration

Environment variables:

* `REDIS_HOST`, `REDIS_PORT` (default 6379), `REDIS_PASSWORD`, `REDIS_SSL`
  (`true` or `false`);
* `LOG_LEVEL` (default `INFO`). At `DEBUG` the activation function logs the
  records it queues.

The activation function takes the country, and for activations the latitude
and longitude rounded to the centre of a 1° cell, from the
`CloudFront-Viewer-Country`, `CloudFront-Viewer-Latitude` and
`CloudFront-Viewer-Longitude` headers. Put CloudFront in front of the load
balancer and forward those headers, or records have no location.

## Development

```
cd lambdas
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/flake8 && .venv/bin/mypy && .venv/bin/pytest -m 'not integration'
```

The integration tests need a Redis server, set by `REDIS_HOST` and friends.

## Releases

`build.py` makes a reproducible zip of the functions and their dependencies.
Pushing a `lambdas-v<version>` tag builds it and attaches the zip and its
SHA-256 to a GitHub release, which deployments pin by version and checksum.
