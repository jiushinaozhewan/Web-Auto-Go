import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { apiClient } from '@/lib/api-client';
import { queryKeys } from '@/lib/query-client';
import type { AppSettings } from '@/types';

export function useAppSettings() {
  return useQuery({
    queryKey: queryKeys.settings.app,
    queryFn: async () => {
      const response = await apiClient.get<AppSettings>('/settings/app');
      return response.data;
    },
  });
}

export function useUpdateAppSettings() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (payload: Partial<AppSettings>) => {
      const response = await apiClient.put<AppSettings>('/settings/app', payload);
      return response.data;
    },
    onSuccess: (data) => {
      queryClient.setQueryData(queryKeys.settings.app, data);
      toast.success('应用设置已保存');
    },
    onError: () => {
      toast.error('应用设置保存失败');
    },
  });
}
