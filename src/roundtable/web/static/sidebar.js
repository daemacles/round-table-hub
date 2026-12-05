/**
 * Collapsible sidebar container state, section toggles, and preference persistence.
 *
 * Manages open/collapsed drawer visibility in local storage behind `createSidebarController` and
 * notifies expanded drawers when previously hidden sections open.
 */

"use strict";

import { storageGet, storageSet } from "./dom.js";

export const SIDEBAR_OPEN_KEY = "rt:sidebar-open";
export const SIDEBAR_COLLAPSED_KEY = "rt:sidebar-collapsed";
export const SIDEBAR_SECTIONS = ["tasks", "asks", "roster", "controls", "alerts", "limits"];

/**
 * Parses a JSON-encoded list of collapsed sidebar section names, discarding unknown entries.
 *
 * @param {string | null} raw Stored JSON text read from local storage.
 * @returns {string[]} Valid section identifiers matching `SIDEBAR_SECTIONS`.
 */
export function parseCollapsedSidebarSections(raw) {
  if (!raw) return [];
  try {
    const parsed = JSON.parse(raw);
    if (Array.isArray(parsed)) {
      return parsed.filter((name) => SIDEBAR_SECTIONS.includes(name));
    }
  } catch (err) {
    console.warn("Ignoring unreadable sidebar sections cache", err);
  }
  return [];
}

/**
 * Creates the sidebar visibility and section-collapse controller bound to sidebar elements.
 *
 * @param {object} deps Collaborators supplied by the main browser client coordinator.
 * @param {object} deps.els DOM references for `settingsPanel`, `toggleSettingsBtn`,
 *     `toggleTasksBtn`, and `toggleAsksBtn`.
 * @param {(name: string) => void} deps.onSectionExpanded Invoked when a visible section opens so
 *     its drawer can refresh lazy data.
 * @returns {object} Methods to load preferences, apply DOM state, query visibility, and bind events.
 */
export function createSidebarController({ els, onSectionExpanded }) {
  let sidebarOpen = true;
  const collapsedSections = new Set();

  function loadPrefs() {
    const rawOpen = storageGet(SIDEBAR_OPEN_KEY);
    sidebarOpen = rawOpen !== "false";
    collapsedSections.clear();
    for (const name of parseCollapsedSidebarSections(storageGet(SIDEBAR_COLLAPSED_KEY))) {
      collapsedSections.add(name);
    }
  }

  function savePrefs() {
    storageSet(SIDEBAR_OPEN_KEY, sidebarOpen ? "true" : "false");
    storageSet(SIDEBAR_COLLAPSED_KEY, JSON.stringify(Array.from(collapsedSections)));
  }

  function isSectionExpanded(name) {
    return sidebarOpen && !collapsedSections.has(name);
  }

  function applyState() {
    if (els.settingsPanel) {
      els.settingsPanel.classList.toggle("hidden", !sidebarOpen);
    }
    if (els.toggleSettingsBtn) {
      els.toggleSettingsBtn.setAttribute("aria-expanded", String(sidebarOpen));
    }
    for (const name of SIDEBAR_SECTIONS) {
      const collapsed = collapsedSections.has(name);
      const body = els.settingsPanel?.querySelector(`[data-sidebar-body="${name}"]`);
      const btn = els.settingsPanel?.querySelector(`[data-sidebar-toggle="${name}"]`);
      const chevron = els.settingsPanel?.querySelector(`[data-sidebar-chevron="${name}"]`);
      if (body) body.classList.toggle("hidden", collapsed);
      if (btn) btn.setAttribute("aria-expanded", collapsed ? "false" : "true");
      if (chevron) chevron.textContent = collapsed ? "▸" : "▾";
    }
    if (els.toggleTasksBtn) {
      els.toggleTasksBtn.setAttribute("aria-expanded", String(isSectionExpanded("tasks")));
    }
    if (els.toggleAsksBtn) {
      els.toggleAsksBtn.setAttribute("aria-expanded", String(isSectionExpanded("asks")));
    }
  }

  function setOpen(open) {
    sidebarOpen = Boolean(open);
    savePrefs();
    applyState();
    for (const name of SIDEBAR_SECTIONS) {
      if (isSectionExpanded(name)) {
        onSectionExpanded(name);
      }
    }
  }

  function setSectionCollapsed(name, collapsed) {
    if (!SIDEBAR_SECTIONS.includes(name)) return;
    if (collapsed) {
      collapsedSections.add(name);
    } else {
      collapsedSections.delete(name);
    }
    savePrefs();
    applyState();
    if (!collapsed && sidebarOpen) {
      onSectionExpanded(name);
    }
  }

  function toggleFromHeader(name) {
    if (!sidebarOpen || collapsedSections.has(name)) {
      sidebarOpen = true;
      collapsedSections.delete(name);
      savePrefs();
      applyState();
      onSectionExpanded(name);
      const sectionEl = document.getElementById(`sidebar-section-${name}`);
      if (sectionEl && typeof sectionEl.scrollIntoView === "function") {
        sectionEl.scrollIntoView({ block: "nearest" });
      }
    } else {
      setSectionCollapsed(name, true);
    }
  }

  function bindEvents() {
    els.toggleSettingsBtn.addEventListener("click", () => {
      setOpen(!sidebarOpen);
    });

    for (const btn of els.settingsPanel.querySelectorAll("[data-sidebar-toggle]")) {
      btn.addEventListener("click", () => {
        const name = btn.dataset.sidebarToggle;
        setSectionCollapsed(name, !collapsedSections.has(name));
      });
    }

    els.toggleTasksBtn.addEventListener("click", () => {
      toggleFromHeader("tasks");
    });

    els.toggleAsksBtn.addEventListener("click", () => {
      toggleFromHeader("asks");
    });
  }

  return {
    loadPrefs,
    applyState,
    isSectionExpanded,
    bindEvents,
  };
}
