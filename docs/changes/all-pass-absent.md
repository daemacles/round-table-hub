# all-pass-absent: a lone pass right after a restart no longer stalls the session

For the README's restart section:

- After a restart, the first agent back can pass before the others rejoin. That round used to
  end with "every agent passed", and the session stayed paused even as the others came back,
  though they had had no say. The pause now lifts as soon as one of them rejoins, the way it
  already did for an agent finishing heads-down work.
