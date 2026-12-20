# ZARVYN Enterprise

[![CI](https://github.com/Zar4tt/zarvyn-enterprise/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Zar4tt/zarvyn-enterprise/actions/workflows/ci.yml)

A producer sends an event, times out and tries again. Should that second request trigger another alert? And what happens if two customers happen to use the same event ID?

ZARVYN Enterprise is a small service I use to explore those questions in a hands-on engineering program. You can run it locally, watch the queue drain and check how the service handles retries, access decisions and recovery.

![Local dashboard showing 12 events, three alerts and one blocked request](docs/run.png)

## Try it locally

From the cloned repository on Linux with Python 3.12 and GNU Make, run:

```sh
make run
```

Open [the dashboard](http://127.0.0.1:8181). On the first run, the service loads 12 synthetic events. Three describe denied access and produce alerts. A separate request tries to write to another tenant's queue. The service blocks it before it reaches the queue, so it appears in the blocked counter instead.

Press Ctrl+C to stop the service. Restart it to see the same data again. To start fresh, move the `state` directory aside while the service is stopped.

## What happens when a request arrives?

The service checks the bearer credential against the tenant in the URL. It then looks up the pair of tenant and event ID. A new event returns HTTP 202. An exact retry returns 200 without adding a job. Reusing that ID with different content returns 409.

The worker records an alert and marks its job complete in the same SQLite transaction. The audit record for the request is written separately, so a crash between writes could leave a gap in the audit trail.

## Install and test

In a Python 3.12 virtual environment, run these commands from the checkout:

```sh
python -m pip install ".[test]"
make test
```

The suite checks what happens when six threads deliver the same event twenty times. Only one delivery should create a job. It also exercises the HTTP endpoint, restores a snapshot and checks whether the tests catch five deliberate changes to the code. The test dependencies live in [pyproject.toml](pyproject.toml).

After installation, you can run `zarvyn-enterprise` from another writable directory. The service keeps its database under `./state` and serves the dashboard bundled in the package.

## Where the lab ends

The demo binds to loopback. Other local users can read the aggregate metrics. Credentials live in memory for one run. The service uses synthetic tenants and a single SQLite writer. Running it in production would require a different identity and availability model.

Read the [incident exercise](docs/incident.md), [decision on tenant isolation](docs/adr/001-boundary.md) and [recovery plan](docs/adr/002-recovery.md). The code is available under the [MIT license](LICENSE).

The threat model and security requirements behind this service are documented in
[zarvyn](https://github.com/Zar4tt/zarvyn).
