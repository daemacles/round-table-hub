# fast-forward-clone-landing: a clone says how to land onto a main checkout

For the README's Development section:

- Run `fast-forward.sh` in a clone of a repository that keeps `main` checked out — the hub's
  directory is one — and git refuses a push of the merged `main` onto it. The run now says so and
  prints the command that does land it: `cd <origin> && git fetch <clone> main && git merge
  --ff-only FETCH_HEAD`. The path shown is the origin's top level as git resolves it, and a bare
  origin, which takes pushes of a checked-out branch just fine, is left alone.
