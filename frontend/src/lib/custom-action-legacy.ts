import type { Action } from '@/types';

export const LEGACY_CUSTOM_ACTION_STORAGE_KEY = 'auto-login-v2.custom-action-types';

export interface LegacyCustomActionDefinition {
  id: string;
  label: string;
  actions: Action[];
}

function cloneActions(actions: Action[]): Action[] {
  return JSON.parse(JSON.stringify(actions || []));
}

function makeLegacyActionId(label: string): string {
  const normalized = label
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9_:-]+/g, '_')
    .replace(/^custom:/, '')
    .replace(/^[_:-]+|[_:-]+$/g, '')
    .slice(0, 80);
  return normalized || `custom_${Date.now().toString(36)}`;
}

export function readLegacyCustomActionDefinitions(): LegacyCustomActionDefinition[] {
  if (typeof window === 'undefined') return [];
  try {
    const raw = window.localStorage.getItem(LEGACY_CUSTOM_ACTION_STORAGE_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter(
        (item): item is LegacyCustomActionDefinition =>
          item &&
          typeof item.id === 'string' &&
          typeof item.label === 'string' &&
          Array.isArray(item.actions),
      )
      .map((item) => ({
        id: item.id,
        label: item.label,
        actions: cloneActions(item.actions),
      }));
  } catch {
    return [];
  }
}

export function saveLegacyCustomActionDefinition(
  label: string,
  actions: Action[],
): LegacyCustomActionDefinition | null {
  if (typeof window === 'undefined') return null;
  const trimmedLabel = label.trim();
  if (!trimmedLabel) return null;

  const current = readLegacyCustomActionDefinitions();
  const existing = current.find((item) => item.label === trimmedLabel);
  const nextItem: LegacyCustomActionDefinition = {
    id: existing?.id || makeLegacyActionId(trimmedLabel),
    label: trimmedLabel,
    actions: cloneActions(actions),
  };
  const next = existing
    ? current.map((item) => (item.id === existing.id ? nextItem : item))
    : [...current, nextItem];

  window.localStorage.setItem(LEGACY_CUSTOM_ACTION_STORAGE_KEY, JSON.stringify(next));
  return nextItem;
}

export function removeLegacyCustomActionDefinitions(ids: string[]) {
  if (typeof window === 'undefined' || ids.length === 0) return;
  const idSet = new Set(ids);
  const next = readLegacyCustomActionDefinitions().filter((item) => !idSet.has(item.id));
  if (next.length === 0) {
    window.localStorage.removeItem(LEGACY_CUSTOM_ACTION_STORAGE_KEY);
    return;
  }
  window.localStorage.setItem(LEGACY_CUSTOM_ACTION_STORAGE_KEY, JSON.stringify(next));
}

export function removeLegacyCustomActionDefinition(id: string) {
  removeLegacyCustomActionDefinitions([id]);
}
