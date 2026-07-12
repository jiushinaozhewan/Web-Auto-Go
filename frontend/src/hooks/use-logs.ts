/**
 * 日志管理相关的 hooks
 *
 * 使用 TanStack Query 管理执行日志的获取、删除等操作。
 */
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import apiClient from '@/lib/api-client';
import { queryKeys } from '@/lib/query-client';

// ============================================================================
// Types
// ============================================================================

export interface ExecutionLog {
  id: number;
  site_id: number;
  site_name: string;
  status: string;
  message: string;
  duration: number;
  logs: string[];
  execution_result?: Record<string, any>;
  execution_results?: Array<Record<string, any>>;
  created_at: string;
  artifacts?: Record<string, string>;
}

export interface ExecutionLogListResponse {
  data: ExecutionLog[];
  total: number;
}

// ============================================================================
// Query Hooks
// ============================================================================

/**
 * 获取所有执行日志
 */
export function useLogs(params?: {
  limit?: number;
  site_name?: string;
  status?: string;
  date_from?: string;
  date_to?: string;
  offset?: number;
}) {
  return useQuery({
    queryKey: [...queryKeys.logs.all, params],
    queryFn: async () => {
      const response = await apiClient.get<ExecutionLogListResponse | ExecutionLog[]>(
        '/sites/logs/all',
        { params },
      );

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
 * 获取指定站点的执行日志
 */
export function useSiteLogs(siteId: number, limit = 50) {
  return useQuery({
    queryKey: [...queryKeys.logs.bySite(siteId), limit],
    queryFn: async () => {
      const response = await apiClient.get<ExecutionLogListResponse | ExecutionLog[]>(
        `/sites/${siteId}/logs`,
        { params: { limit } },
      );

      if (Array.isArray(response.data)) {
        return { data: response.data, total: response.data.length };
      }

      return response.data;
    },
    enabled: !!siteId,
  });
}

/**
 * 获取单条执行日志
 */
export function useLog(id: number) {
  return useQuery({
    queryKey: queryKeys.logs.detail(id),
    queryFn: async () => {
      const response = await apiClient.get<ExecutionLog>(`/sites/logs/${id}`);
      return response.data;
    },
    enabled: !!id,
  });
}

// ============================================================================
// Mutation Hooks
// ============================================================================

/**
 * 删除单条日志
 */
export function useDeleteLog() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (id: number) => {
      await apiClient.delete(`/sites/logs/${id}`);
      return id;
    },
    onSuccess: () => {
      // 删除成功后，刷新日志列表
      queryClient.invalidateQueries({ queryKey: queryKeys.logs.all });
    },
  });
}

/**
 * 清空所有日志
 */
export function useDeleteAllLogs() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async () => {
      const response = await apiClient.delete('/sites/logs/all');
      return response.data;
    },
    onSuccess: () => {
      // 清空成功后，刷新日志列表
      queryClient.invalidateQueries({ queryKey: queryKeys.logs.all });
    },
  });
}
