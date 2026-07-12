import { useMutation, useQuery } from '@tanstack/react-query';
import apiClient from '@/lib/api-client';
import { queryKeys } from '@/lib/query-client';
import type {
  CaptchaSolveRequestPayload,
  CaptchaSolveResponsePayload,
  CaptchaStrategyInfo,
} from '@/types';

export function useCaptchaStrategies() {
  return useQuery({
    queryKey: [...queryKeys.captcha.strategies],
    queryFn: async () => {
      const response = await apiClient.get<CaptchaStrategyInfo[]>('/captcha/strategies');
      return response.data;
    },
  });
}

export function useCaptchaTest() {
  return useMutation({
    mutationFn: async (payload: CaptchaSolveRequestPayload) => {
      const response = await apiClient.post<CaptchaSolveResponsePayload>('/captcha/test', payload);
      return response.data;
    },
  });
}
