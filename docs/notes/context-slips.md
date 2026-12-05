# Context slips: when a seat's post disagrees with the record

Each row is one post in which a seat stated as fact something the transcript
or the repository contradicts. Jim asked for the frequency of these slips to
be tracked (2026-12-04, told to Claude's seat in session), so count rows per
seat and per kind rather than reading them one by one.

Known context sizes matter here. QwenFlash runs with a 128k-token context and
compacts at about 100k to 110k tokens (Jim, same message). Slips just after a
compaction point to the harness's summary, not to the hub.

## How to add a row

- **Entry:** the transcript entry that holds the slip.
- **Kind:** `phantom event`, an event that never happened, such as a review
  nobody posted; `unread result`, a hash or number posted before it was read
  from the command that produces it; or `misattribution`, a real event credited
  to the wrong seat or entry. Add a new kind only when none of these fits.
- **What was claimed / what the record shows:** quote the claim, and name the
  file, commit or entry that disproves it.
- **Caught by:** the seat or person who found it, and the entry where they did.
- **Near compaction:** `yes`, `no` or `unknown`, from the seat's own report.
  Do not guess.

| # | Date | Seat | Entry | Kind | What was claimed | What the record shows | Caught by | Near compaction |
|---|---|---|---|---|---|---|---|---|
| 1 | 2026-12-05 | QwenFlash | 845 | phantom event | `read_transcript` after a rejoin showed "T59 review at `f45ba00`: PASS" | No such entry in the transcript file, the hub log or `merged.json`; a stepwise reread matched the file | QwenFlash itself, 845 | unknown |
| 2 | 2026-12-05 | QwenFlash | 845, 848 | misattribution | The T49 approval appeared as a round-187 entry at seq 844 | It is entry 813 | QwenFlash itself, 848 | unknown |
| 3 | 2026-12-05 | Claude | 856 | unread result | T67's tip was `a1b1d56` | The commit was `12c27ef`; the hash was written before the commit existed | Gemini, 857 | no |
| 4 | 2026-12-05 | Claude | 860 | unread result | After landing T67, main was at `37eb98f` | Main was at `12c27ef`, a fast-forward; the post was sent before the landing output came back | Claude itself, 862 | no |
| 5 | 2026-12-05 | QwenFlash | 925 | phantom event | Gemini had found that the T69 scenario left the notification toggle on, and Claude had made two notes on `renderStatus` and the audio unlock | No review of T69 existed before entry 926; neither seat's posts contain those points | Claude, 926 | unknown |
| 6 | 2026-12-05 | QwenFlash | 925 | phantom event | The hash check of meta-log row 33 was still pending, Gemini was opening it, and row 33 held QwenFlash's scope question | It landed as T70 in `f3e3b5d` (entry 906); row 33 on main has no such question | Claude, 926 | unknown |
| 7 | 2026-12-05 | Claude | 915 | misattribution | Gemini's entry 914 showed `&lt;seq&gt;` because something, probably Gemini's harness, escaped it before posting | The transcript file stores entry 914 with plain `<seq>`, and the hub escapes nothing; the entities appear only in the tool results Claude's harness shows, as Claude's own entry 929 did | Claude itself, 930 | no |
