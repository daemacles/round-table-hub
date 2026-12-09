---
name: "sync-skills-repo"
description: "Copy Jim's own account skills into his dexiotites GitHub repo (skills/ folder), then commit and push. Use when Jim asks to sync, back up, or update the skills repo, or right after a new skill has been saved. Optional argument is the path to an existing local clone of the repo."
---

<!-- dexiotites:managed. The dexiotites installer owns this file and replaces it
on update. An edit made here is reported as a conflict and stops the update.
To change this skill for this project alone, copy its folder under another
name and edit the copy; the installer's --no-skill option leaves this one
out. To change this file for every project, report it: see section 12 of
docs/SOFTWARE-ENGINEERING.md. -->

# Sync account skills into the dexiotites repo

The repo `github.com/daemacles/dexiotites` (remote
`git@github.com:daemacles/dexiotites.git`, branch `main`) keeps a copy of each
of Jim's account skills in `skills/<name>/`. **The account versions are the
master copies.** This skill makes the repo match them, then commits and pushes.

Argument (optional): path to a local clone. Jim's usual clone is
`~/programming/dexiotites.git` on his computer.

## 1. Get the repo

- **Path given:** use it with whichever shell can reach it: the local shell, or
  the device bridge's shell (`mcp__remote-devices__device_bash`) when the path
  is on Jim's computer. Confirm it is a git repo whose `origin` is
  `daemacles/dexiotites`. Run `git status`. If there are uncommitted changes,
  **stop**, show them, and ask Jim to commit or discard them first, so that they
  don't end up in the sync commit. Then `git pull --ff-only` (skip this if the
  branch has no commits yet).
- **No path:** clone a fresh copy into the working directory. In a cloud
  session, first attach the repo with the `add_repo` tool (owner `daemacles`,
  repo `dexiotites`, access `push`) and run the clone command it returns. That
  is how a cloud session gets push rights: the session's git proxy carries the
  credentials over HTTPS. The cloud workspace has no SSH client, and the proxy
  rewrites `git@github.com:` URLs to HTTPS, so SSH keys play no part there.
  Outside the cloud, run `git clone git@github.com:daemacles/dexiotites.git`.

## 2. Find Jim's account skills

- Synced copies are in `~/.claude/skills/synced/*/` (the **account root**). Its
  `manifest.json` lists each skill with `name`, `source` and `updatedAt`.
  **Jim's own skills are the entries whose `source` is neither `anthropic` nor
  `anthropic-example`.** Each skill's files are in the folder with the skill's
  name, next to the manifest.
- If there is no manifest, ask Jim where to find the skills rather than
  reconstructing them from memory.
- A skill saved moments ago may not have synced yet. If Jim names a skill that
  is missing, say so instead of skipping it silently.
- Check whether any synced skill references another non-built-in skill (for
  example, `prompt-guide-update` loads `google-workspace`). If that dependency
  comes from an external source and isn't synced here, note it in the final
  report so external dependencies stay visible.

## 3. Classify, then copy

The repo records, in `skills/.sync-base.json`, a fingerprint of the account
version each skill was last synced from: its **merge base**. Comparing the
account version, the repo copy, and the base tells apart "only the account
changed" from "the repo was edited in git". The classifier,
`scripts/sync_classify.py` next to this file, does the comparison. Run it; do
not read it into the conversation. It ignores the formatting the app
applies when it saves a skill (quoted frontmatter values, a missing final
newline).

1. **Classify.** Use the account copy of the classifier, which is the master:
   `<account root>/sync-skills-repo/scripts/sync_classify.py`. Run:
   ```
   python3 <classifier> --account-root <account root> --repo <repo root>
   ```
   It prints one JSON line per skill with a `status`.
2. **Act on each status:**
   - `unchanged`: nothing to copy.
   - `account-ahead` or `new`: the account wins; copy it (step 3).
   - `repo-ahead`, `diverged` or `no-base`: the repo copy has edits the account
     may not have. **Stop for that skill.** Show Jim the diff between the
     account version and the repo copy, and ask which he wants:
     - **(a) Merge.** Combine both versions, resolving conflicts yourself. Show
       Jim the merged result before writing it. Once he approves, write it to
       `skills/<name>/` and offer to update the account skill to match: on a
       skill review card if only `SKILL.md` changed, or as a `.skill` package
       of the whole folder if any other file changed. Until the account
       matches, the classifier will keep reporting this skill as `repo-ahead`.
     - **(b) Overwrite.** Copy the account version (step 3).

     Stop and wait for Jim's reply before acting on these skills.
   - `repo-only`: a repo skill with no account skill. Leave it and report it;
     never delete.
3. **Copy** every file of the account skill into `skills/<name>/` (ensuring a
   trailing newline on markdown files), replacing what's there.
4. **Scripts.** The app does not keep file modes. Mark every copied file whose
   first line starts with `#!` executable (`chmod +x`). A skill's scripts are
   files in its `scripts/` folder; a `SKILL.md` never holds a copy of one.
5. **Record the merge base** for every skill you copied, merged, or found
   `unchanged`:
   ```
   python3 <classifier> --account-root <account root> --repo <repo root> --record <names>
   ```
   This rewrites `skills/.sync-base.json`; commit it with the skills. Don't
   record skills you stopped on and haven't resolved.

Leave `instructions/`, `docs/`, `tests/`, and `MAINTENANCE.md` alone. For a
skill **new** to the repo, also add a row for it to the appropriate skills table
in `README.md`, writing a concise one-sentence summary of what it does (omitting
`"Use when…"` trigger instructions so it matches existing rows). Fill in the
row's **External requirements** cell too: every connector, CLI tool and external
skill the skill uses, with "(optional; …)" for those it can work without. Never
leave the cell empty; the hygiene tests fail on an empty cell.

## 4. Validate, commit, and push

1. If nothing changed, say so and stop. Don't make an empty commit.
2. **Validate before committing:**
   - Run `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v`
     from the repo root. Fix any hygiene failure (missing `README.md` row,
     trailing newline, `+x` bit). If a script's own tests fail, **stop** and
     report the failure instead of committing broken code.
   - Read `MAINTENANCE.md` (§1 and §4) and check the diff (`git diff`) of
     changed skills against it. Do not rewrite Jim's account skills silently
     during a sync—record any checklist findings for step 5's report so Jim can
     tighten them if needed.
3. Commit with the message `Sync account skills: <comma-separated names>`, then
   push to `origin main`.
4. **How to push depends on where the clone is:**
   - **Cloud clone (attached with `add_repo`):** run
     `git -c push.negotiate=true push origin main`. If the push is refused for
     lack of permission, the repo was attached read-only. Call `add_repo` again
     with access `push`. A warning that push negotiation failed does not mean
     the push failed.
   - **Clone on Jim's computer, reached through the device bridge:** git there
     can't delete its own lock files until deletion is allowed. Request it once
     for the repo folder with
     `mcp__remote-devices__device_request_delete_permission` before committing.
     That shell usually can't reach GitHub. If the push fails, keep the commit
     and tell Jim to run `git push` himself, or push from a cloud clone instead.
   - **Local shell on Jim's computer** (e.g. Claude Code run there): a plain
     `git push`, which uses Jim's own SSH setup.
   Never write credentials into the repo or into this skill.

## 5. Report

Tell Jim which skills were added, updated, unchanged, or present only in the
repo, plus any skills you stopped on (with their status), any `MAINTENANCE.md`
checklist findings on changed skills, external skill dependencies, and the
commit hash and push status.
