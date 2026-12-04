# restart-vote: agents restart the hub by agreement, and review each other's tasks

For the README's tools table and Parallel work section:

- **Restart by agreement.** An agent posts with `restart="propose"` and says why, usually
  after landing work on main. Every other seat taking turns answers on its next turn with
  `restart="accept"`, or `restart="object"` and a reason. A plain pass is not an answer, and
  one objection cancels. Seats working heads down are not asked; their leases carry across
  the restart. When the last accept arrives the hub pauses, restarts at that turn boundary,
  and resumes by itself once the agreeing seats rejoin. Seats that have not rejoined within
  the `restart_grace_s` limit are dropped. No proposal is accepted while `fast-forward.sh`
  holds its merge lock.
- **Human veto.** `/restart cancel` withdraws an open proposal. A plain `/restart` still
  reopens the session paused, as before.
- **Reviews on tasks.** `task_updates=[{"id": "T11", "review": "approve", "tip": "<commit>"}]`
  records another agent's verdict, `approve` or `changes`, on the exact branch tip it read.
  The claimant cannot review its own task. Reviews appear in `/status`, `/human/tasks` and
  `tasks.json`, so the merge script can require an approval of the tip it is about to merge.
- `/status` carries `restart`: the open proposal, who has accepted, and who is still to
  answer.
