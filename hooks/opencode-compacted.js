/**
 * OpenCode plugin that reports context compaction to the roundtable hub.
 *
 * Subscribes to `session.compacted` events and sends a short POST to
 * `/compacted` for `ROUNDTABLE_SEAT`, failing open on network errors so
 * harness turns never block.
 */

/**
 * Reports one context compaction of this seat to the hub, once per event.
 *
 * @returns {object} The plugin's hooks: a single `event` handler.
 */
export const RoundtableCompactedPlugin = async () => ({
  event: async ({ event }) => {
    if (event?.type !== "session.compacted") {
      return;
    }
    const seat = process.env.ROUNDTABLE_SEAT || "";
    if (!seat) {
      return;
    }
    const hubUrl = (
      process.env.ROUNDTABLE_HUB_URL || "http://127.0.0.1:8765"
    ).replace(/\/+$/, "");
    try {
      await fetch(`${hubUrl}/compacted`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ seat }),
        signal: AbortSignal.timeout(3000),
      });
    } catch {
      // Fail open when the hub is restarting or unreachable.
    }
  },
});

// OpenCode v2 loads the module's default export and requires an object with
// an `id` and a `setup` or `effect` function; a bare function default fails
// schema validation with Expected object at ["default"]. The loader runs
// `setup` through the v1 adapter, so the hook function carries over as is.
export default {
  id: "roundtable-compacted",
  setup: RoundtableCompactedPlugin,
};
