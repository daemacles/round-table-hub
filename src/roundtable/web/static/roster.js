/**
 * Participant roster panel rendering and status badge classification.
 *
 * Determines seat badges strictly by hub-reported state precedence and delegates lease countdown
 * display to `tasks.js`.
 */

import { el } from "./dom.js";
import { formatLeaseRemaining } from "./tasks.js";
import { formatTime } from "./time.js";

/**
 * Computes the primary status badge descriptor for a roster seat in trust-precedence order.
 *
 * A seat's badge reflects the first hub-known condition among `vacant`, `your turn`, `leaving`,
 * `heads down`, `disconnected`, `skipped`, `quiet`, and `waiting - passed`.
 *
 * @param {object} seat Seat status entry from `/status` roster data.
 * @param {object} s Session status snapshot containing `holder` and `deadline`.
 * @param {number} nowMs Current epoch milliseconds used for deadline and quietness checks.
 * @param {number} quietAfterMs Elapsed silence threshold in milliseconds before marking `quiet`.
 * @returns {{ label: string, cls: string, title: string, dim: boolean }} Badge display info.
 */
export function seatBadge(seat, s, nowMs, quietAfterMs) {
  const lastSeen = typeof seat.last_seen === "string" ? formatTime(seat.last_seen) : "never";
  const lastSeenMs = typeof seat.last_seen === "string" ? Date.parse(seat.last_seen) : NaN;
  const headsDownMs =
    typeof seat.heads_down_until === "string" ? Date.parse(seat.heads_down_until) : NaN;
  // A seat's badge is the first state the hub knows the seat is in, in the order a reader
  // would trust it. Only `quiet` is inferred, from how long the seat has been silent while
  // the rotation still expects it; every other label is a fact the hub holds. The page used
  // to infer `stale` from the call time alone, so a heads-down or skipped seat read as dead
  // (docs/notes/meta-log.md row 30).
  if (seat.claimed !== true) {
    return {
      label: "vacant",
      cls: "bg-slate-800/90 border-slate-600 text-slate-400",
      title: "Seat is vacant — waiting for agent to join",
      dim: true,
    };
  }
  if (seat.name === s.holder) {
    return {
      label: "your turn",
      cls: "bg-indigo-950/70 border-indigo-700/70 text-indigo-200",
      title: `Holds the token${s.deadline ? `, turn ends ${formatTime(s.deadline)}` : ""}`,
      dim: false,
    };
  }
  if (seat.leaving) {
    return {
      label: "leaving",
      cls: "bg-amber-950/80 border-amber-700/70 text-amber-300",
      title: `Asked to leave; the seat is removed at the next boundary. Last call ${lastSeen}`,
      dim: true,
    };
  }
  if (Number.isFinite(headsDownMs) && headsDownMs > nowMs) {
    // An automatic yield is the hub saying "still thinking, token moved on"
    // (docs/plans/SPEC.md, automatic heads down); a reader should see it differs from a
    // seat that asked for the lease to work a task elsewhere.
    if (seat.heads_down_auto === true) {
      return {
        label: "heads-down auto",
        cls: "bg-cyan-950/70 border-cyan-700/70 text-cyan-300",
        title: `Thinking on its turn; the hub passed the token on. Back in rotation after ${formatTime(seat.heads_down_until)}`,
        dim: true,
      };
    }
    const reason =
      typeof seat.heads_down_reason === "string" ? seat.heads_down_reason.trim() : "";
    return {
      label: "heads down",
      cls: "bg-cyan-950/70 border-cyan-700/70 text-cyan-200",
      title: reason
        ? `Heads down on "${reason}"; back in rotation after ${formatTime(seat.heads_down_until)}`
        : `Working elsewhere; back in rotation after ${formatTime(seat.heads_down_until)}`,
      dim: true,
    };
  }
  if (seat.disconnected === true) {
    // The hub marked the seat disconnected: it made no call for longer than any working
    // seat stays silent, so the rotation passes over it until its next call (docs/plans/SPEC.md,
    // Failure handling). Unlike `quiet`, this is a fact the hub holds, not an inference.
    return {
      label: "disconnected",
      cls: "bg-rose-950/70 border-rose-800/80 text-rose-300",
      title: `No call since ${lastSeen}; skipped in the rotation until it calls again`,
      dim: true,
    };
  }
  if (seat.timed_out) {
    return {
      label: "skipped",
      cls: "bg-amber-950/80 border-amber-700/70 text-amber-300",
      title: "Missed too many turns in a row; passed over until it asks for a turn",
      dim: true,
    };
  }
  if (Number.isFinite(lastSeenMs) && nowMs - lastSeenMs > quietAfterMs) {
    return {
      label: "quiet",
      cls: "bg-amber-950/80 border-amber-700/70 text-amber-300",
      title: `No call since ${lastSeen}, over 2x wait_hold_s ago; the rotation still expects it`,
      dim: true,
    };
  }
  if (seat.passed === true) {
    return {
      label: "waiting - passed",
      cls: "bg-slate-800/90 border-slate-600 text-slate-300",
      title: `Passed this round. Last call ${lastSeen}`,
      dim: false,
    };
  }
  return {
    label: "waiting",
    cls: "bg-emerald-950/70 border-emerald-800/80 text-emerald-300",
    title: `Last call ${lastSeen}`,
    dim: false,
  };
}

/**
 * Creates the participant roster panel renderer bound to roster DOM elements and lease lookups.
 *
 * @param {object} deps Collaborators supplied by the main browser client coordinator.
 * @param {object} deps.els DOM references for `rosterCount` and `rosterList`.
 * @param {(seatName: string) => object | undefined} deps.findActiveLease Looks up an active
 *     heads-down task lease held by the named seat.
 * @returns {{ render: (s: object) => void }} Roster render handle invoked on status updates.
 */
export function createRosterPanel({ els, findActiveLease }) {
  function render(s) {
    const roster = s.roster || [];
    const waitHoldS = Number(s.limits && s.limits.wait_hold_s) || 150;
    const quietAfterMs = waitHoldS * 2 * 1000;
    const nowMs = Date.now();
    els.rosterCount.textContent = String(roster.length);
    els.rosterList.replaceChildren();
    if (!roster.length) {
      els.rosterList.appendChild(el("li", "text-slate-500 italic", "No agents have joined."));
      return;
    }
    roster.forEach((seat, idx) => {
      const isHolder = seat.name === s.holder;
      const hasClaimInfo = typeof seat.claimed === "boolean";
      const badge = hasClaimInfo ? seatBadge(seat, s, nowMs, quietAfterMs) : null;
      let cardStyle = "border-slate-800 bg-slate-950/60";
      if (isHolder) {
        cardStyle = "border-indigo-500/70 bg-indigo-950/30";
      } else if (badge && badge.label === "vacant") {
        cardStyle = "border-dashed border-slate-700 bg-slate-950/35 opacity-75";
      } else if (badge && badge.dim) {
        cardStyle = "border-slate-800 bg-slate-950/40 opacity-65";
      }
      const item = el("li", `rounded-md border px-2.5 py-2 ${cardStyle}`);
      const top = el("div", "flex flex-wrap items-center gap-1.5");
      top.appendChild(el("span", "font-mono text-slate-500", `${idx + 1}.`));
      top.appendChild(el("span", "font-semibold text-slate-100", seat.name));

      if (badge) {
        const chip = el(
          "span",
          `${isHolder ? "" : "ml-auto "}px-1.5 py-0.5 rounded border text-[10px] font-medium ${badge.cls}`,
          badge.label
        );
        chip.dataset.seatState = badge.label;
        chip.title = badge.title;
        if (isHolder) {
          top.appendChild(
            el("span", "ml-auto px-1.5 py-0.5 rounded bg-indigo-600/30 border border-indigo-500/40 text-indigo-200 text-[10px] font-medium", "holds token")
          );
          top.appendChild(chip);
        } else {
          top.appendChild(chip);
        }
      } else if (isHolder) {
        top.appendChild(
          el("span", "ml-auto px-1.5 py-0.5 rounded bg-indigo-600/30 border border-indigo-500/40 text-indigo-200 text-[10px] font-medium", "holds token")
        );
      }

      const activeLease = findActiveLease(seat.name);
      const reason =
        typeof seat.heads_down_reason === "string" ? seat.heads_down_reason.trim() : "";
      if (activeLease) {
        const rem = formatLeaseRemaining(activeLease.heads_down_until);
        if (rem) {
          top.appendChild(
            el(
              "span",
              "px-1.5 py-0.5 rounded bg-cyan-950/80 border border-cyan-700/70 text-cyan-200 text-[10px] font-mono",
              `heads-down ${activeLease.id} · ${rem}`
            )
          );
        }
      } else if (seat.heads_down_auto !== true && reason && seat.heads_down_until) {
        const rem = formatLeaseRemaining(seat.heads_down_until);
        if (rem) {
          const reasonChip = el(
            "span",
            "px-1.5 py-0.5 rounded bg-cyan-950/80 border border-cyan-700/70 text-cyan-200 text-[10px] font-mono",
            `heads-down: ${reason} · ${rem}`
          );
          reasonChip.dataset.headsDownReason = reason;
          top.appendChild(reasonChip);
        }
      }
      // A seat outside the rotation for a reason the badge already names needs no second chip;
      // the one left is a seat that has joined but waits for the next round to take turns.
      if (badge && badge.label === "waiting" && !seat.in_rotation) {
        top.appendChild(
          el("span", "px-1.5 py-0.5 rounded bg-slate-800 border border-slate-700 text-slate-300 text-[10px]", "joins next round")
        );
      }
      item.appendChild(top);
      if (seat.description) {
        item.appendChild(el("p", "mt-1 text-slate-400 break-words", seat.description));
      }
      els.rosterList.appendChild(item);
    });
  }

  return { render };
}
