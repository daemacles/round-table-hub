---
title: N-Version Implementation
help: Coordinate clean-room variants before comparing and converging.
defaults:
  n: 3
---

Run an `{n}`-way comparison on **{task}**:

- Keep each variant clean-room and isolated on its own branch or worktree with
  tests proving the contract.
- Compare correctness, edge-case coverage, complexity, and check results side by
  side before choosing what lands on `main`.
