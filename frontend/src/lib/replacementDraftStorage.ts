/**
 * Safe localStorage draft persistence for Replacement workflows
 * (ReplacementPOS, ReplaceProduct, ReturnToStock) so scanned items,
 * prices, tags, and customer selections survive page refreshes or network errors.
 */
import { workspaceStorageKey } from './workspaceStorage';

export function loadReplacementDraft<T>(key: string): T | null {
  try {
    if (typeof window === 'undefined' || !window.localStorage) return null;
    const raw = window.localStorage.getItem(workspaceStorageKey(key));
    if (!raw) return null;
    return JSON.parse(raw) as T;
  } catch {
    return null;
  }
}

export function saveReplacementDraft<T>(key: string, value: T): void {
  try {
    if (typeof window === 'undefined' || !window.localStorage) return;
    window.localStorage.setItem(workspaceStorageKey(key), JSON.stringify(value));
  } catch {
    // Ignore storage quota / private-mode errors
  }
}

export function clearReplacementDraft(key: string): void {
  try {
    if (typeof window === 'undefined' || !window.localStorage) return;
    window.localStorage.removeItem(workspaceStorageKey(key));
  } catch {
    // Ignore storage errors
  }
}
