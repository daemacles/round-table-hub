# status-session: a stable session name in /status

For the README's description of the human routes:

- `/status`, and the `status` inside each `/human/events` reply, carry `session`: the time of the
  session's first transcript entry. It stays the same when a restart reopens the session and
  differs between sessions, so clients can key anything they save, such as the web page's
  reading position, by it.
