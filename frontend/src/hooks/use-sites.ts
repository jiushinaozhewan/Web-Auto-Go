/**
 * 站点管理相关的 hooks
 *
 * 使用 TanStack Query 管理站点数据的获取、更新、删除等操作。
 */
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import apiClient from '@/lib/api-client';
import { queryKeys } from '@/lib/query-client';
import type { AuthStateStatus, Site, SiteScriptExport } from '@/types';

// ============================================================================
// Types
// ============================================================================

export type SiteCreateRequest = Omit<Site, 'id' | 'created_at' | 'updated_at'>;
export type SiteUpdateRequest = Partial<SiteCreateRequest>;

// ============================================================================
// Query Hooks
// ============================================================================

/**
 * 获取所有站点列表
 */
export function useSites() {
  return useQuery({
    queryKey: queryKeys.sites.all,
    queryFn: async () => {
      // 桌面端跨域（tauri/webview -> http://127.0.0.1）时，FastAPI 的自动 slash 重定向（307）
      // 可能被 WebView/CORS 策略拦截并表现为 Network Error，因此这里统一使用带尾斜杠的路径。
      const response = await apiClient.get<{ data: Site[]; total: number } | Site[]>('/sites/');

      // 兼容两种返回结构：
      // 1) 旧版：直接返回数组
      // 2) 新版：返回 { data, total }
      if (Array.isArray(response.data)) {
        return { data: response.data, total: response.data.length };
      }

      return response.data;
    },
  });
}

/**
 * 获取单个站点详情
 */
export function useSite(id: number) {
  return useQuery({
    queryKey: queryKeys.sites.detail(id),
    queryFn: async () => {
      const response = await apiClient.get<Site>(`/sites/${id}`);
      return response.data;
    },
    enabled: !!id, // 只有 id 存在时才执行查询
  });
}

// ============================================================================
// Mutation Hooks
// ============================================================================

/**
 * 创建站点
 */
export function useCreateSite() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (data: SiteCreateRequest) => {
      const response = await apiClient.post<Site>('/sites/', data);
      return response.data;
    },
    onSuccess: () => {
      // 创建成功后，使站点列表缓存失效，触发重新获取
      queryClient.invalidateQueries({ queryKey: queryKeys.sites.all });
    },
  });
}

/**
 * 导入站点脚本
 */
export function useImportSiteScript() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (data: SiteScriptExport) => {
      const response = await apiClient.post<Site>('/sites/import', data);
      return response.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.sites.all });
    },
  });
}

/**
 * 导出站点脚本
 */
export function useExportSiteScript() {
  return useMutation({
    mutationFn: async (id: number) => {
      const response = await apiClient.get<SiteScriptExport>(`/sites/${id}/export`);
      return response.data;
    },
  });
}

/**
 * 更新站点
 */
export function useUpdateSite() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async ({ id, data }: { id: number; data: SiteUpdateRequest }) => {
      const response = await apiClient.put<Site>(`/sites/${id}`, data);
      return response.data;
    },
    onSuccess: (_, variables) => {
      // 更新成功后，使相关缓存失效
      queryClient.invalidateQueries({ queryKey: queryKeys.sites.all });
      queryClient.invalidateQueries({ queryKey: queryKeys.sites.detail(variables.id) });
    },
  });
}

/**
 * 删除站点
 */
export function useDeleteSite() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (id: number) => {
      await apiClient.delete(`/sites/${id}`);
      return id;
    },
    onSuccess: () => {
      // 删除成功后，使站点列表缓存失效
      queryClient.invalidateQueries({ queryKey: queryKeys.sites.all });
    },
  });
}

/**
 * 切换站点启用状态
 */
export function useToggleSite() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (id: number) => {
      const response = await apiClient.post<Site>(`/sites/${id}/toggle`);
      return response.data;
    },
    onSuccess: (_, id) => {
      // 切换成功后，使相关缓存失效
      queryClient.invalidateQueries({ queryKey: queryKeys.sites.all });
      queryClient.invalidateQueries({ queryKey: queryKeys.sites.detail(id) });
    },
  });
}

/**
 * 真实复验站点登录态
 */
export function useVerifySiteAuthState() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async ({ id, checkUrl }: { id: number; checkUrl?: string }) => {
      const response = await apiClient.post<AuthStateStatus>(`/sites/${id}/auth-state/verify`, {
        check_url: checkUrl,
      });
      return response.data;
    },
    onSuccess: (_, variables) => {
      queryClient.invalidateQueries({ queryKey: queryKeys.sites.all });
      queryClient.invalidateQueries({ queryKey: queryKeys.sites.detail(variables.id) });
    },
  });
}
