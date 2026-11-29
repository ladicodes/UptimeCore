# Contributing to UptimeCore

Thanks for your interest in improving UptimeCore. The project is intentionally small and educational. The most useful contributions keep it readable, correct and easy to demonstrate.

## Local setup

You need Python 3.11+, Docker with Compose v2, Bash and curl. See the [README prerequisites](README.md#prerequisites) for macOS notes.

```bash
git clone https://github.com/ladicodes/UptimeCore.git
cd UptimeCore
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
./scripts/start.sh            # start app1, app2 and Nginx
.venv/bin/python -m uptimecore
```

Stop the stack with `./scripts/stop.sh`.

## Testing

Run these before opening a pull request:

```bash
.venv/bin/python -m pytest -v                                   # unit tests, no Docker needed
UPTIMECORE_INTEGRATION=1 .venv/bin/python -m pytest -v tests/integration   # real Docker; stack must be running
for f in scripts/*.sh; do bash -n "$f"; done                    # shell syntax check
```

If you change monitoring, recovery, the scripts, `nginx.conf` or `docker-compose.yml`, also run `./scripts/demo.sh` and confirm it completes.

Unit tests must not touch real Docker, the network beyond `127.0.0.1`, or real sleeps. Use the fakes in [`tests/conftest.py`](tests/conftest.py). CI runs the unit tests on Python 3.11 and 3.12. It also runs the integration test and the demo on Linux.

## Coding standards

- **Style.** Follow the existing code: PEP 8, type hints on public functions, short docstrings that explain *why*, and lines under about 120 characters.
- **Dependencies.** Prefer the standard library. Do not add runtime dependencies without discussing it in an issue first.
- **Docker access.** All Docker commands go through [`uptimecore/docker_cli.py`](uptimecore/docker_cli.py), as fixed argument lists with no shell. Never pass user input to a command. Never widen the container allowlist in `config.py` or mount the Docker socket into a container.
- **Tests.** Behaviour changes need tests. Bug fixes should include a test that fails without the fix.
- **Measured claims.** Any timing or success-rate figure in the docs must come from an actual run. Commit the matching report in `docs/demo-results/`.
- **Commits.** Use [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `test:`, `docs:`, `ci:`, `chore:`, `refactor:`). Keep each commit to one logical change.

## Reporting issues

- Search the [existing issues](https://github.com/ladicodes/UptimeCore/issues) first.
- Use the **Bug report** or **Feature request** template.
- For bugs, include the exact commands, the relevant output (monitor log, `logs/incidents.jsonl`, `docker logs`), and your OS, Python and Docker versions.

**Security vulnerabilities:** do not open a public issue. Contact the maintainer privately through their [GitHub profile](https://github.com/ladicodes) and allow time for a fix before disclosing.

## Pull requests

1. Fork the repository and create a branch from `main` (for example `fix/dashboard-crash`).
2. Keep the pull request focused on one change. Open an issue first for larger changes.
3. Make sure the tests above pass, and update the README or `docs/` if behaviour or usage changes.
4. Fill in the pull request template, linking the related issue.
5. CI must pass before review. Expect review feedback; small follow-up commits are fine.

By contributing, you agree that your contributions are licensed under the project's [MIT License](LICENSE).
