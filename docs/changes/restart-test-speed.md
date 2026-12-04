# restart-test-speed: the end-to-end restart test no longer sets the suite's floor

For the README's development section and the meta log:

- The slowest test, about 16 s, was the end-to-end `/restart` test, and 15 s of it was waste.
  Its final stop signal reached the old hub process while it was still shutting down for the
  restart. That process swallowed the signal and started the new one anyway, and the new one
  was killed only when the harness's 15 s stop timeout ran out. The test now waits for the
  restarted hub to answer before stopping it, using `wait_until_restarted` in
  `tests/conftest.py`, and takes about 3 s.
- Found on the way, not changed: a Ctrl+C that lands on the hub during the second or so of an
  in-place restart is swallowed the same way, and the hub comes back up. Press it again once
  the hub is back.
