# Interview Guide

Fifteen short questions and answers about how UptimeCore works and why it is built this way. Numbers come from the measured demo runs in the [README](../README.md#demonstration-results-measured).

## Health checks and traffic

**1. How does an HTTP health check work here?**
UptimeCore sends `GET /health` to each instance's own port (5001, 5002), bypassing Nginx so it knows exactly which instance is failing. A check passes only on HTTP 200 with a JSON body of `{"status": "ok"}`, received within 2 s. Anything else counts as a failure, and the specific reason is recorded: refused, timeout, a 5xx status or a bad body. The check measures latency with `time.perf_counter()`.

**2. How does Nginx distribute traffic, and what happens when an instance dies?**
Nginx uses round-robin across the `upstream` servers, which gave an exact 5/5 split in the demo. When a connection to app1 fails, `proxy_next_upstream error timeout http_502…` retries that same request on app2. Because of `max_fails=1 fail_timeout=10s`, app1 is then skipped for 10 s, after which one real request is sent to test it. This is *passive* health checking: Nginx learns from failed traffic rather than probing. It is why clients saw 600/600 successes even though app1 was down for about 7 s.

**3. What's the difference between a TCP connect timeout and an HTTP read timeout?**
- **Connect timeout:** the TCP three-way handshake (SYN, SYN-ACK, ACK) never completes, for example because the host is gone and packets are silently dropped.
- **Read timeout:** the connection is established but the server doesn't send a response, for example a hung or overloaded process.
- **Connection refused:** different from both. The host answered with a RST because nothing is listening, so it fails instantly.

The demo showed this difference. After `docker stop`, Nginx got an instant `refused (111)`. After `docker kill`, one attempt hit Nginx's 1 s `proxy_connect_timeout` (`timed out (110)`), so that request took 981 ms. The tests cover a read timeout with a real socket that accepts connections and never replies.

**4. Why set explicit timeouts at all?**
Defaults are long: Nginx waits 60 s by default, and Python's `urlopen` waits forever without a timeout. A hung dependency then ties up workers and connections until everything stalls, so one slow component spreads failure to the rest. Short timeouts turn "hangs" into fast, retryable errors. The trade-off is that a timeout set too short causes false failures under normal load.

## Processes, containers and resources

**5. What's the difference between a process and a container?**
A container is just a process on the host's Linux kernel, isolated with namespaces and limited with cgroups. Namespaces give it its own PID tree, network stack and filesystem view, and cgroups cap its CPU and memory. Here, gunicorn runs as PID 1 inside the container (exec-form `CMD`), so it receives `docker stop`'s SIGTERM directly and shuts down gracefully. That took 0.54 s in the demo. `docker kill` sends SIGKILL, which can't be caught. Seen from the host, `ps` shows gunicorn as an ordinary process.

**6. How are CPU, memory and disk measured, and what's the catch?**
psutil reads OS counters.
- **CPU:** a percentage over an interval, so UptimeCore samples a 0.5 s baseline first; a single instant reading means nothing.
- **Memory:** uses `available`, not `free`, because the Linux page cache is reclaimable.
- **Disk:** usage of a specific mount.

The catch is *where* you measure. On macOS, psutil reports the Mac, not Docker's Linux VM. Container numbers therefore come separately from `docker stats` (cgroup accounting) and are labelled as such. Container memory percentages are relative to the VM's ~1.9 GB, not the Mac's 8 GB.

**7. Why do warnings fire on a threshold transition rather than every cycle?**
Repeating the same warning every 5 s buries everything else in the log. UptimeCore logs a warning once, when the threshold is first crossed. The dashboard keeps showing it for as long as it's true. The same idea stops incidents being duplicated.

## Detection and recovery

**8. Why wait for two consecutive failures?**
A single failed check is often noise: a GC pause, a dropped packet, a slow request. Requiring 2 in a row trades detection speed for fewer false restarts, and an unnecessary restart is itself an outage. The cost is a worst case of about `interval × threshold` = 10 s. Measured detection was 5.7–6.5 s across four runs.

**9. Walk through automated recovery.**
1. After 2 consecutive failures, the service is marked `RECOVERING` and an incident opens.
2. UptimeCore runs `docker restart -t 5 <container>`, which also starts a stopped container.
3. It polls `/health` every 0.5 s for up to 20 s.
4. If `/health` passes, the service is `HEALTHY` and the incident is logged with its durations.
5. If not, it retries, up to 3 attempts with a 2 s backoff, and then marks the service `UNHEALTHY` for a human.

Each service has its own thread, so recovering app1 never delays checks on app2.

**10. How do you stop it from restart-looping?**
There are two limits:
- **Per incident:** at most 3 restarts.
- **Across incidents:** at most 5 restarts per container in any 10-minute sliding window. This catches a container that passes `/health` and then crashes again a minute later.

When either limit is hit, UptimeCore stops and asks for a human. That matches Kubernetes' CrashLoopBackOff: repeating a fix that isn't working just adds load and noise.

**11. How did you keep the Docker access safe?**
- **Only the monitor talks to Docker.** It runs as a trusted process on the host, and no container mounts `/var/run/docker.sock`; access to that socket is effectively root on the host.
- **One module builds the commands.** `docker_cli.py` is the only code that calls Docker. It uses fixed argument lists with no shell, so injection isn't possible.
- **Allowlisted targets.** It refuses any container name not in a hard-coded allowlist. A test confirms that `uptimecore-app1; rm -rf /` is rejected before any process is spawned.

## Reliability and incident response

**12. Availability versus reliability: which did this system achieve?**
- **Availability** is the fraction of time or requests served successfully. Clients measured 100% over 600 requests in each of four runs.
- **Reliability** is how rarely components fail. One instance was 0% available for about 7 s, every time it was killed.

Redundancy plus failover converts poor component reliability into good service availability. It's honest to say "no client-visible errors in this test", not "zero downtime". A higher, concurrent load could still catch in-flight requests failing.

**13. What do MTTD and MTTR look like here, and where would you cut first?**
Mean time to detect was about 6 s. Mean time to recover, from detection to healthy, was 0.7–2.6 s. Detection dominates the outage, so the cheapest gain is a shorter check interval: 2 s would give a worst case of about 4 s, at the cost of more checks and a higher risk of false positives. A faster restart wouldn't help much.

**14. What makes a useful incident record?**
It needs:
- **What happened:** the service, the failure reason, and the action taken with its outcome.
- **When:** first failure, detection and resolution times as UTC timestamps.
- **How long:** durations from a monotonic clock, so a wall-clock jump can't corrupt them.

It should also be written once per incident, not once per failed check. JSON Lines works well: it's append-only, survives a crash mid-file, and `tail`, `grep` and `jq` can read it. The incident report in `docs/` was written by lining up this log with Nginx's error log and the traffic log.

**15. What are this system's main limitations?**
- UptimeCore itself is a single point of failure, and it doesn't alert anyone.
- Detection is bounded by polling.
- Restart is its only remedy, which won't fix a bad deploy or a broken dependency.
- `/health` proves liveness, not correctness.
- The results come from one machine at low load.

In production you'd run the orchestrator's own probes (Kubernetes liveness and readiness probes), with metrics in Prometheus, alerting and runbooks. This project shows the mechanism underneath those tools.

## Linux troubleshooting commands

| Command | What it tells you | In this project |
|---|---|---|
| `ps aux \| grep gunicorn` | Is the process running, its PID and user | gunicorn runs as `appuser`, not root |
| `top` / `htop` (`top -o cpu` on macOS) | Live CPU and memory per process | Spot what's loading the host |
| `df -h` | Disk usage per filesystem | `df -h /System/Volumes/Data` on macOS |
| `free -h` | Memory, including reclaimable cache (Linux) | On macOS + Colima, run `colima ssh -- free -h` to see Docker's VM (the slim app image has no `free`) |
| `ss -tlnp` | Listening TCP sockets and their owners (Linux) | Is anything listening on :5000? |
| `lsof -nP -iTCP:5001 -sTCP:LISTEN` | `ss` equivalent on macOS | Which process owns the published port |
| `curl -sS -w '%{http_code} %{time_total}s\n' http://127.0.0.1:5001/health` | Status and latency of one check | A manual health check |
| `curl -v http://127.0.0.1:8080/` | Full request and response, including headers | `X-Upstream` shows which instance answered |
| `docker ps -a` / `docker compose ps --all` | Container state, including exited ones | Was app1 stopped or crashed? |
| `docker logs --tail 50 uptimecore-nginx` | Container stdout and stderr | Nginx's `connect() failed` / `upstream timed out` lines |
| `docker inspect -f '{{.State.Status}} {{.RestartCount}}' uptimecore-app1` | Exact state and restart count | Confirms `restart: "no"` |
| `docker stats --no-stream` | Container CPU and memory (cgroups) | Same source as the dashboard's container rows |
| `tail -f logs/incidents.jsonl \| jq .` | Incidents as they're written | Incident history |
