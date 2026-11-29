# Incident Report: app1 outage, 2026-11-29

| | |
|---|---|
| **Incident ID** | `app1-20261129T155841Z` |
| **Severity** | SEV-3: one of two instances down; no client-visible errors |
| **Status** | Resolved automatically by UptimeCore |
| **Duration** | 7.33 s (container exited → verified healthy) |
| **Source data** | [demo-results/run-20261129-165922-stop.md](demo-results/run-20261129-165922-stop.md), plus the local incident log, monitor log and `docker logs uptimecore-nginx` (runtime logs are not committed) |

> This was a planned failure, injected by `scripts/demo.sh` to exercise detection and recovery. All timings below are measured.

## Summary

At 15:58:34 UTC, container `uptimecore-app1` was stopped with `docker stop`. UptimeCore's direct health checks against `127.0.0.1:5001/health` failed twice in a row, and UptimeCore declared app1 unhealthy **6.45 s** after the container exited. It ran `docker restart -t 5 uptimecore-app1`, and `/health` passed again **0.88 s** later.

Nginx routed every request to app2 for the whole outage. All 600 client requests in the 60 s test window succeeded.

## Timeline (UTC)

| Time | Event | Source |
|---|---|---|
| 15:58:34.331 | `docker stop -t 5 uptimecore-app1` issued (failure injected) | demo.sh |
| 15:58:34 | Nginx: `connect() failed (111: Connection refused)` to `172.30.50.11:5000`, then `upstream server temporarily disabled`. The request was retried on app2. | nginx error log |
| 15:58:34.871 | Container exited (gunicorn shut down gracefully on SIGTERM in 0.54 s) | demo.sh |
| 15:58:36.309 | UptimeCore check 1/2 failed: `connection error: connection refused` | monitor log |
| 15:58:41.321 | Check 2/2 failed, so app1 was declared **UNHEALTHY** and recovery attempt 1/3 started | monitor log, incident record |
| 15:58:42.201 | `/health` returned 200 `{"status": "ok"}`, so app1 was declared **RECOVERED** | incident record |
| 15:58:42 onwards | Nginx resumed sending traffic to app1 once its `fail_timeout` (10 s) expired | traffic log |

## Impact

**Client traffic**, measured at ~10 req/s through Nginx by `scripts/traffic.py`:

| Window | Requests | Succeeded | Served by | p95 latency | Max latency |
|---|---|---|---|---|---|
| Before failure | 120 | 100% | app1 60 / app2 60 | 8.8 ms | 21.8 ms |
| During `docker stop` | 6 | 100% | app1 1 / app2 5 | 11.0 ms | 11.0 ms |
| app1 down | 73 | 100% | app2 73 | 15.5 ms | 31.8 ms |
| After recovery | 401 | 100% | app1 184 / app2 217 | 9.9 ms | 31.6 ms |
| **Total** | **600** | **600 (100%)** | | 10.3 ms | 31.8 ms |

- **Capacity:** reduced to 50% for 7.33 s. At this load app2 handled everything without any rise in latency.
- **User impact:** none observed. This rests on one sequential client at 10 req/s. With higher concurrency, requests already in flight to app1 at the moment it stopped could still fail, so this run doesn't show that the setup has zero downtime.

## Detection

UptimeCore checks each instance directly every 5 s and needs 2 consecutive failures, so worst-case detection is about 10 s. Here:

- **Waiting for the next check:** 1.44 s, from the container exiting to the first failed check.
- **Confirming the failure:** 5.01 s, from the first failed check to the second.

Nginx noticed the failure first, on its next request to app1, through passive checking. But Nginx only routes around a failure. It doesn't report or repair it.

## Root cause

The failure was injected deliberately with `docker stop`. In a real incident the same signal, `connection refused` on the health port, would mean the process had exited: a crash, OOM kill or failed deploy.

## Resolution

UptimeCore ran `docker restart -t 5 uptimecore-app1` on its first attempt, out of a maximum of 3. Docker's restart policy for app1 is `no`, so this recovery was entirely UptimeCore's doing. Recovery was confirmed by polling `/health` every 0.5 s until it passed, not by assuming the restart worked.

## What went well

- No client-visible errors: Nginx's `proxy_next_upstream` retried the failed connection on app2.
- Recovery was verified, not assumed, and took under a second once triggered.
- The incident was logged exactly once, with timestamps that line up across the monitor log, the Nginx log and the traffic log.

## What could be better

| Issue | Possible action |
|---|---|
| Most of the 7.33 s outage (6.45 s) was spent detecting the failure | Shorten the interval to 2 s (worst case about 4 s), or have Nginx's error log trigger an immediate check |
| No alert was sent; the incident was only visible in the terminal and the log | Forward incidents to a pager or chat webhook |
| After recovery, app1 got no traffic for up to 10 s (Nginx `fail_timeout`) | Acceptable at this scale; reduce `fail_timeout` if rebalancing speed matters |
| In a related `docker kill` run, one request waited the full 1 s `proxy_connect_timeout` before failover | Lower the connect timeout (e.g. 300 ms) on a low-latency local network |
