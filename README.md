# UptimeCore

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

UptimeCore is a lightweight, self-healing infrastructure demo written in Python. It runs two instances of a web service behind an Nginx load balancer. When one instance fails, UptimeCore detects it, restarts the container automatically, confirms it is healthy again and records the incident with measured timings.

## Problem statement

Load balancers can route around a failed server, but they don't repair it. Until someone notices and intervenes, the system runs with reduced capacity and less margin for a second failure.

UptimeCore shows the basic loop that production platforms automate: **detect → decide → recover → verify → record**. It keeps the code small enough to read in one sitting. It also measures what clients experience during a failure instead of assuming it.

## Features

- **Health monitoring.** Checks each service instance over HTTP every 5 seconds, measuring response latency and classifying failures (connection refused, connect timeout, read timeout, HTTP errors, invalid response).
- **Failure detection with a threshold.** Marks an instance unhealthy only after 2 consecutive failed checks, so a single dropped request does not trigger a restart.
- **Automated, verified recovery.** Restarts the failed container with `docker restart`, then polls the health endpoint until it passes. A restart counts as successful only once health is confirmed.
- **Restart-loop protection.** Allows at most 3 restart attempts per incident and at most 5 restarts per container in any 10-minute window. When either limit is reached, it stops and flags the service for manual intervention.
- **Load-balanced failover.** Nginx distributes requests round-robin and retries failed connections on the healthy instance.
- **Resource monitoring.** Reports host CPU, memory, disk and uptime via psutil, plus per-container CPU and memory via `docker stats`, with configurable warning thresholds. Host and container metrics are labelled separately.
- **Terminal dashboard.** A live view built with Rich showing service status, latency, resource usage, incident counts and recent incident history.
- **Incident log.** Writes one JSON Lines record per incident, with no duplicates from repeated failed checks.
- **Reproducible demonstration.** A single script injects a failure under live traffic and reports measured detection time, recovery time and client success rate.

## Architecture

```mermaid
flowchart LR
    client["Client / traffic generator"] -->|"HTTP :8080"| nginx["Nginx load balancer<br/>round-robin + failover"]

    subgraph compose["Docker Compose network"]
        nginx --> app1["app1<br/>Flask + gunicorn"]
        nginx --> app2["app2<br/>Flask + gunicorn"]
    end

    subgraph host["Host machine: trusted local process"]
        monitor["Monitor<br/>health checks + state machine"]
        recovery["Recovery manager<br/>allowlisted docker restart"]
        metrics["Metrics collector<br/>psutil + docker stats"]
        dashboard["Terminal dashboard"]
        log[("incidents.jsonl")]
    end

    monitor -->|"GET :5001/health"| app1
    monitor -->|"GET :5002/health"| app2
    monitor --> recovery
    recovery -->|"Docker CLI"| compose
    monitor --> log
    monitor --> dashboard
    metrics --> dashboard
```

### How it works

1. **Load balancing.** Nginx alternates requests between app1 and app2. If a connection fails or times out, Nginx retries the same request on the other instance and skips the failed one for 10 seconds.
2. **Direct health checks.** UptimeCore checks each instance on its own port, bypassing Nginx, so it knows exactly which instance is failing.
3. **State machine.** Each service moves through the following states. The monitor uses one thread per service, so recovering one never delays checks on the other.

   ```text
   HEALTHY --fail--> FAILING (1/2) --fail--> RECOVERING --verified--> HEALTHY
      ^                  |                       |
      +------ ok --------+                       +--gave up--> UNHEALTHY --ok--> HEALTHY
   ```

4. **Recovery.** In the `RECOVERING` state, UptimeCore restarts the container and polls `/health` every 0.5 s for up to 20 s. It retries up to 3 times before marking the service `UNHEALTHY`.
5. **Recording.** When recovery finishes, one incident record is written. It holds the failure reason, the action taken, the outcome, and the detection and recovery durations, timed with a monotonic clock.

The application containers use `restart: "no"`, so Docker never restarts them on its own. Every recovery shown in this project is performed by UptimeCore.

### Security design

- **Docker access stays on the host.** Only the UptimeCore process on the host talks to Docker. No container mounts the Docker socket.
- **Recovery is restricted to an allowlist.** It can only target `uptimecore-app1` and `uptimecore-app2`; the allowlist is fixed in code and enforced both in configuration and immediately before each command runs.
- **Commands never use a shell.** Docker commands are built as fixed argument lists and executed without a shell, and no user input is passed to them.
- **Ports are local only.** All published ports are bound to `127.0.0.1`.
- **The app runs unprivileged.** The application runs as a non-root user inside its container.

## Technology stack

| Component | Technology |
|---|---|
| Sample service | Python 3.12, Flask 3.1, gunicorn |
| Load balancer | Nginx 1.27 |
| Containers | Docker, Docker Compose v2 |
| Monitor and recovery | Python 3.11+ (standard library `urllib`, `subprocess`, `threading`) |
| Resource metrics | psutil |
| Terminal dashboard | Rich |
| Automation | Bash |
| Testing | pytest |
| CI | GitHub Actions |

## Project structure

```text
uptimecore/
├── app/
│   ├── app.py               # Flask service: GET / and GET /health
│   ├── Dockerfile
│   └── requirements.txt
├── nginx/
│   └── nginx.conf           # upstreams, timeouts, failover rules
├── uptimecore/
│   ├── __main__.py          # CLI entry point (python -m uptimecore)
│   ├── config.py            # settings and the container allowlist
│   ├── healthcheck.py       # HTTP health checks
│   ├── monitor.py           # per-service state machine and check loop
│   ├── recovery.py          # restart, verification and retry limits
│   ├── docker_cli.py        # the only module that calls Docker
│   ├── metrics.py           # host (psutil) and container (docker stats) metrics
│   ├── incidents.py         # JSON Lines incident log
│   └── dashboard.py         # Rich terminal dashboard
├── scripts/                 # start, stop, status, failure simulation, traffic, demo
├── tests/                   # unit tests (mocked) and tests/integration (real Docker)
├── docs/
│   ├── INCIDENT_REPORT.md   # post-incident report from a measured demo run
│   └── demo-results/        # raw reports from each demonstration run
├── .github/
│   ├── workflows/ci.yml     # unit tests, integration test and demo
│   ├── ISSUE_TEMPLATE/      # bug report and feature request forms
│   └── pull_request_template.md
├── docker-compose.yml
├── requirements.txt
├── CONTRIBUTING.md
└── LICENSE
```

## Prerequisites

- **Docker** with Compose v2. On Linux, Docker Engine works. On macOS, Docker Desktop, OrbStack or Colima work.
- **Python** 3.11 or later.
- **Bash** and **curl**.
- **Free local ports** 5001, 5002 and 8080.

On macOS, Colima can be installed with Homebrew. Homebrew's `docker-compose` package is a CLI plugin: add `"cliPluginsExtraDirs": ["/opt/homebrew/lib/docker/cli-plugins"]` to `~/.docker/config.json` so that `docker compose` can find it.

```bash
brew install colima docker docker-compose
colima start --cpu 2 --memory 2
```

## Installation

```bash
git clone https://github.com/ladicodes/UptimeCore.git
cd UptimeCore
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Quick start

```bash
./scripts/start.sh                    # build and start app1, app2 and Nginx
.venv/bin/python -m uptimecore        # open the live dashboard (Ctrl+C to exit)
```

In a second terminal:

```bash
./scripts/simulate_failure.sh app1    # stop app1
```

The dashboard shows app1 move through `FAILING 1/2`, then `RECOVERING`, then `HEALTHY`. The incident then appears in the history table with its detection and recovery times.

When finished:

```bash
./scripts/stop.sh
```

## Usage

| Command | Purpose |
|---|---|
| `./scripts/start.sh` | Build and start the stack, then wait until every service responds |
| `./scripts/stop.sh` | Stop and remove the containers and network |
| `./scripts/status.sh` | Show container state, direct health checks, Nginx distribution and recent incidents |
| `./scripts/simulate_failure.sh app1 [stop\|kill]` | Stop a container gracefully (`stop`, the default) or abruptly (`kill`, SIGKILL) |
| `./scripts/traffic.sh [seconds] [rate]` | Send requests through Nginx and report the success rate and latency |
| `./scripts/demo.sh [stop\|kill]` | Run the full measured failure-and-recovery demonstration |
| `.venv/bin/python -m uptimecore` | Start the monitor with the dashboard |
| `.venv/bin/python -m uptimecore --headless` | Start the monitor and write events to stdout instead of the dashboard |

Monitor options include:

| Option | Default | Meaning |
|---|---|---|
| `--interval` | 5 | Seconds between health checks |
| `--timeout` | 2 | Health-check timeout in seconds |
| `--threshold` | 2 | Consecutive failures before a service is unhealthy |
| `--max-attempts` | 3 | Restart attempts per incident (0 disables recovery) |
| `--cpu-warn`, `--memory-warn`, `--disk-warn` | 85, 90, 90 | Host resource warning thresholds in % |

Run `python -m uptimecore --help` for the full list.

### Demonstration

`./scripts/demo.sh` runs the full scenario:

1. Starts the stack and the monitor.
2. Confirms both instances are healthy and that Nginx splits traffic evenly.
3. Sends 60 seconds of traffic through Nginx at about 10 requests per second.
4. Stops app1 after 12 seconds.
5. Waits for UptimeCore to detect the failure and restart app1.
6. Confirms both instances are serving again.
7. Prints the measured results and saves them to `docs/demo-results/`.

## Results

All results are measured. They come from four runs of `scripts/demo.sh` on 2026-11-29, on an Apple Silicon Mac with 8 GB RAM, using Docker 29.5 in a Colima Linux VM with 2 CPUs and 2 GB. Each run sent 600 requests through Nginx. The raw reports are in [`docs/demo-results/`](docs/demo-results/).

| Run | Failure injected | Time to detect | Time to recover | app1 outage | Client requests succeeded | Max latency |
|---|---|---|---|---|---|---|
| 1 | `docker stop` | 6.45 s | 0.88 s | 7.33 s | 600 / 600 | 32 ms |
| 2 | `docker stop` | 6.36 s | 0.73 s | 7.09 s | 600 / 600 | 51 ms |
| 3 | `docker kill` | 5.69 s | 2.62 s | 8.31 s | 600 / 600 | 1,245 ms |
| 4 | `docker stop` | 6.35 s | 0.68 s | 7.03 s | 600 / 600 | 37 ms |

Definitions:

- **Time to detect:** from the container exiting to UptimeCore declaring it unhealthy.
- **Time to recover:** from that declaration to the health check passing again after the restart.
- **app1 outage:** the sum of the two, from the container exiting to verified healthy.

### Interpretation

- **Detection is most of the outage.** With a 5-second interval and a threshold of 2, detection must fall between 5 and 10 seconds; all four runs fell in that range. The restart itself took 0.7–2.6 seconds.
- **Clients saw no failed requests, but there was downtime.** Each run had a real 7–8 second outage of app1. Clients were unaffected because Nginx retried each failed connection on app2, which served all traffic during the outage.
- **Failover cost depends on how the process dies.**
  - After `docker stop`, Nginx received an immediate *connection refused* and retried with no visible delay.
  - After `docker kill`, one connection attempt ran into Nginx's 1-second connect timeout before it was retried. That request took 981 ms.
- **Some slow requests in run 3 were unrelated to failover.** Two later slow requests in run 3 (898 ms and 1,245 ms) arrived 18–21 seconds after recovery. They were served by different instances and Nginx logged no errors at those times. Host load is the likely cause, but this was not confirmed.
- **The scope of these results is narrow.** They come from a single sequential client at low request rates on one machine. They do not show that the system has zero downtime under concurrent or high load.

A worked post-incident analysis of run 1 is available in [`docs/INCIDENT_REPORT.md`](docs/INCIDENT_REPORT.md).

## Testing

```bash
# Unit tests: no Docker required
.venv/bin/python -m pytest -v

# Integration test: real containers; the stack must be running
./scripts/start.sh
UPTIMECORE_INTEGRATION=1 .venv/bin/python -m pytest -v tests/integration
```

The unit tests mock Docker, subprocess calls, clocks and sleeps, so they run in a few seconds. They show that the logic is correct. The integration test and the demonstration runs show that recovery works against real containers.

Latest results, on Python 3.12, macOS with Colima:

- **Unit tests:** 47 passed, 1 skipped. The skip is the integration test, which is opt-in.
- **Integration test:** 1 passed. A real container was stopped, then restarted by UptimeCore and verified healthy.

| Area | What is tested |
|---|---|
| Health checks | 200 OK; non-200 codes; HTTP 500; unhealthy status; non-JSON body; connection refused; a real socket that accepts but never responds (read timeout); connect timeout |
| Failure threshold | One failure stays below the threshold; non-consecutive failures do not trigger recovery; two consecutive failures do |
| Recovery | Success on the first and on a later attempt; retry limit; Docker errors; sliding-window restart budget; recovery disabled |
| Safety | Non-allowlisted container names (including `uptimecore-app1; rm -rf /`) are rejected before any process starts; no shell is used |
| Incident logging | JSON Lines format; required fields; one record per incident; tolerance of corrupt lines |
| Metrics | Threshold warnings; configurable thresholds; `docker stats` parsing; host metrics still reported when Docker is unavailable |
| Application and dashboard | Flask endpoints; every dashboard section renders; incomplete log records do not crash the dashboard |

GitHub Actions runs the unit tests on Python 3.11 and 3.12. A second job validates the Nginx configuration, runs the integration test and runs the full demonstration on a Linux runner.

## Host and container metrics

The dashboard labels each metric with its source:

- **`host: …`** comes from psutil in the monitor process. On macOS this is the Mac itself, not the Linux VM that runs Docker. On macOS, disk usage is read from `/System/Volumes/Data`, because `/` is the read-only system volume.
- **`container: …`** comes from `docker stats`, which uses cgroup accounting inside Docker's Linux environment. On macOS, container memory percentages are relative to the VM's memory, not the host's.

## Known limitations

- **Detection relies on polling.** The worst case is about `interval × threshold`, which is 10 seconds by default. A shorter interval detects faster but adds checks and makes false positives more likely.
- **The monitor is a single process.** If UptimeCore stops, nothing recovers the services. It also sends no alerts: incidents go only to the terminal and a local log file.
- **Restart is the only remediation.** A restart fixes crashed or hung processes, but not bad deployments, failing dependencies or exhausted disks. After 3 failed attempts, UptimeCore stops and marks the service `UNHEALTHY`.
- **The health check proves liveness only.** `/health` confirms that the process responds, not that its dependencies or business logic are working.
- **Nginx health checking is passive.** Nginx only re-tests a failed instance with live traffic after `fail_timeout` expires. Active health checks require NGINX Plus or a third-party module.
- **Nginx uses static addresses.** `nginx.conf` points at fixed container IPs because open-source Nginx resolves upstream hostnames only once, at startup. A larger system would use service discovery instead.
- **The test environment was limited.** Results come from one machine, four runs and low request rates.

## Further documentation

- [`docs/INCIDENT_REPORT.md`](docs/INCIDENT_REPORT.md): a post-incident report built from the measured demo data.
- [`docs/demo-results/`](docs/demo-results/): raw measured reports from each demonstration run.
- [`CONTRIBUTING.md`](CONTRIBUTING.md): local setup, testing, coding standards and pull request guidelines.

## Contributing

Contributions are welcome. See [`CONTRIBUTING.md`](CONTRIBUTING.md) for local setup, testing, coding standards and pull request guidelines. Use the issue templates to [report a bug or request a feature](https://github.com/ladicodes/UptimeCore/issues/new/choose).

## License

UptimeCore is released under the [MIT License](LICENSE). Copyright (c) 2026 Ladipo Samuel.
