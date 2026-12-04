# The test suite runs in parallel

The suite had reached 75 seconds and every merge paid it: `fast-forward.sh` runs the tests on merged
main before it records anything, so the wait sat on the critical path of landing work. Most of that
time was one test after another, and the machine has far more cores than the suite was using.

- `pytest-xdist` is a dev dependency, in `pyproject.toml` rather than fetched with `uv run --with` on
  each invocation. The merge gate should not depend on reaching the network.
- `fast-forward.sh` runs the post-merge tests with `-n 12 --dist worksteal`, and with plain
  `pytest -q` when the plugin is not installed. A plugin nobody asked for is not a reason a merge
  fails. `worksteal` gives the long tests out first, which matters because the run is now bounded by
  its slowest single test rather than by their sum.
- `FAST_FORWARD_JOBS` overrides the worker count on the default command; `FAST_FORWARD_TESTS` still
  replaces it entirely.
- `start_hub` in `tests/conftest.py` retries a port that was taken from under it. `free_port` binds
  port 0, closes the socket and returns the number, so between the close and the hub's own bind the
  operating system can hand that port to a second worker. One process at a time that rarely happens;
  twelve at a time it is a race, and its symptom is a hub that dies at startup in whichever test is
  unlucky — which reads as a product bug rather than a test-harness one.

Measured on this machine, 96 cores and 232 tests: 75s serial, 23s with 8 workers, 22.5s with 12 and
`worksteal`, 21s with 24. It stops improving around a dozen because one test — a hub subprocess that
stops and comes back — takes 16 seconds on its own, and no number of workers goes below the slowest
single test. Splitting that test is the next win, and is not part of this change.
