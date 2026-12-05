/**
 * Shared DOM construction and safe local storage helpers for the browser client.
 *
 * Centralizes lightweight element creation and exception-guarded storage access across modules.
 */

"use strict";

/**
 * Creates a DOM element with optional CSS classes and text content.
 *
 * @param {string} tag HTML tag name to create.
 * @param {string} [className] Space-delimited CSS class list applied when non-empty.
 * @param {*} [text] Value converted with `String` and assigned to `textContent` when non-nullish.
 * @returns {HTMLElement} Newly created element node.
 */
export function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

/**
 * Reads a key from browser local storage, returning `null` if storage is blocked or unavailable.
 *
 * @param {string} key Storage key to look up.
 * @returns {string | null} Stored value, or `null` when missing or inaccessible.
 */
export function storageGet(key) {
  try {
    return window.localStorage.getItem(key);
  } catch (_err) {
    return null;
  }
}

/**
 * Writes a value to browser local storage, ignoring quota or permission errors.
 *
 * @param {string} key Storage key to update.
 * @param {string} value String value to store.
 */
export function storageSet(key, value) {
  try {
    window.localStorage.setItem(key, value);
  } catch (_err) {
    // Ignore storage quota or disabled localStorage errors.
  }
}

/**
 * Removes a key from browser local storage, ignoring permission errors when storage is disabled.
 *
 * @param {string} key Storage key to delete.
 */
export function storageRemove(key) {
  try {
    window.localStorage.removeItem(key);
  } catch (_err) {
    // Ignore disabled localStorage errors.
  }
}
