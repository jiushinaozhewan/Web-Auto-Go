import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { apiClient } from '@/lib/api-client';
import { queryKeys } from '@/lib/query-client';
import type { AISettings, AIProfileId } from '@/types';

export function useAISettings() {
  return useQuery({
    queryKey: queryKeys.settings.ai,
    queryFn: async () => {
      const response = await apiClient.get<AISettings>('/settings/ai');
      return response.data;
    },
  });
}

export function useUpdateAISettings() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (payload: AISettings) => {
      const response = await apiClient.put<AISettings>('/settings/ai', payload);
      return response.data;
    },
    onSuccess: (data) => {
      queryClient.setQueryData(queryKeys.settings.ai, data);
      toast.success('AI 配置已保存');
    },
    onError: () => {
      toast.error('AI 配置保存失败');
    },
  });
}

export function useResetAIUsage() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (profileId: AIProfileId) => {
      await apiClient.post(`/settings/ai/${profileId}/usage/reset`);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.settings.ai });
      toast.success('Token 用量已清零');
    },
    onError: () => {
      toast.error('Token 用量清零失败');
    },
  });
}
