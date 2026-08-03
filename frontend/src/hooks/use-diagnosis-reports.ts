import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import apiClient from '@/lib/api-client';
import { queryKeys } from '@/lib/query-client';
import type { DiagnosisReportListResponse } from '@/types';

/**
 * 诊断报告列表（只读）。list 响应已含完整证据包，详情由页面本地从列表选取，
 * 无需额外 detail 请求。可选 siteId 过滤。
 */
export function useDiagnosisReports(siteId?: number) {
  return useQuery({
    queryKey: queryKeys.diagnosisReports.list(siteId),
    queryFn: async () => {
      const response = await apiClient.get<DiagnosisReportListResponse>('/diagnosis-reports/', {
        params: siteId == null ? undefined : { site_id: siteId },
      });
      return response.data;
    },
  });
}

export function useDeleteDiagnosisReport() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (reportId: number) => {
      await apiClient.delete(`/diagnosis-reports/${reportId}`);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.diagnosisReports.all });
      queryClient.invalidateQueries({ queryKey: queryKeys.aiSuggestions.all });
    },
  });
}

export function useDeleteDiagnosisReports() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (ids: number[]) => {
      const response = await apiClient.post<{ requested: number; deleted: number }>(
        '/diagnosis-reports/bulk-delete',
        { ids },
      );
      return response.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.diagnosisReports.all });
      queryClient.invalidateQueries({ queryKey: queryKeys.aiSuggestions.all });
    },
  });
}
