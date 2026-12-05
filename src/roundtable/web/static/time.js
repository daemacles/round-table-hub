/**
 * Browser-side local time formatting helpers for transcripts and turn deadlines.
 *
 * Keeps the hub backend in UTC while rendering timestamps and deadlines in the browser's local
 * time zone, per transcript entry 849.
 */

"use strict";

/**
 * Formats a Date as a 24-hour local clock string with a short time zone name when available.
 *
 * @param {Date} date Instant to format in the browser's detected time zone.
 * @returns {string} Formatted local time string, falling back to `Date#toTimeString`.
 */
function formatLocalClock(date) {
  try {
    const fmt = new Intl.DateTimeFormat(undefined, {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hourCycle: "h23",
      timeZoneName: "short",
    });
    const parts = {};
    for (const part of fmt.formatToParts(date)) {
      parts[part.type] = part.value;
    }
    if (parts.hour && parts.minute && parts.second) {
      return parts.timeZoneName
        ? `${parts.hour}:${parts.minute}:${parts.second} ${parts.timeZoneName}`
        : `${parts.hour}:${parts.minute}:${parts.second}`;
    }
  } catch (_err) {
    // Fall back to Date#toTimeString when Intl.DateTimeFormat is unavailable.
  }
  return date.toTimeString().replace(/\s*\(.*\)$/, "");
}

/**
 * Converts a UTC ISO-8601 timestamp or server deadline string to local browser time.
 *
 * Handles turn-deadline strings carrying a trailing countdown suffix across UTC midnight
 * boundaries within 12 hours of `nowMs`, and passes empty or non-date strings through unchanged.
 *
 * @param {*} isoTs UTC ISO-8601 timestamp, deadline clock text, or passthrough value.
 * @param {number} [nowMs=Date.now()] Reference epoch milliseconds for resolving UTC rollover.
 * @returns {string} Localized time string, or empty string when `isoTs` is falsy.
 */
export function formatTime(isoTs, nowMs = Date.now()) {
  if (!isoTs) return "";
  if (typeof isoTs === "string") {
    const deadlineMatch = /^(\d{2}):(\d{2}):(\d{2})Z(\s*\(.*\))?$/.exec(isoTs.trim());
    if (deadlineMatch) {
      const ref = new Date(nowMs);
      let utcMs = Date.UTC(
        ref.getUTCFullYear(),
        ref.getUTCMonth(),
        ref.getUTCDate(),
        Number(deadlineMatch[1]),
        Number(deadlineMatch[2]),
        Number(deadlineMatch[3])
      );
      // Handle UTC midnight rollover between the deadline clock and nowMs.
      if (utcMs < nowMs - 43200000) utcMs += 86400000;
      else if (utcMs > nowMs + 43200000) utcMs -= 86400000;
      return `${formatLocalClock(new Date(utcMs))}${deadlineMatch[4] || ""}`;
    }
  }
  const ms = Date.parse(isoTs);
  if (Number.isFinite(ms)) {
    return formatLocalClock(new Date(ms));
  }
  return String(isoTs);
}
