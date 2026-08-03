import type { CustomAction } from '@/types';

export type CustomActionScope = 'global' | 'site';

export function getCustomActionScope(action: Pick<CustomAction, 'scope' | 'site_id'>): CustomActionScope {
  if (action.scope === 'site' || (action.scope == null && action.site_id != null)) {
    return 'site';
  }
  return 'global';
}

export function isCustomActionVisibleForSite(
  action: Pick<CustomAction, 'enabled' | 'scope' | 'site_id'>,
  siteId?: number | null,
): boolean {
  if (!action.enabled) return false;
  const scope = getCustomActionScope(action);
  if (scope === 'global') return true;
  if (siteId == null) return true;
  return action.site_id === siteId;
}

export function filterCustomActionsForSite(
  actions: CustomAction[] | undefined,
  siteId?: number | null,
): CustomAction[] {
  return (actions || []).filter((action) => isCustomActionVisibleForSite(action, siteId));
}

export function getCustomActionScopeLabel(action: Pick<CustomAction, 'scope' | 'site_id'>): string {
  if (getCustomActionScope(action) === 'site') {
    return action.site_id != null ? `站点 #${action.site_id}` : '站点专属';
  }
  return '全局';
}

export function getCustomActionSourceLabel(action: Pick<CustomAction, 'source'>): string | null {
  if (action.source === 'ai_suggestion') return 'AI 建议';
  if (action.source === 'legacy_migration') return '旧版迁移';
  if (action.source === 'import') return '导入';
  return null;
}
