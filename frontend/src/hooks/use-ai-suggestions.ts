/**
 * AI 建议候选 · 查询 + 试跑 + 采纳（Phase 2 · §7 · 2C 前端）。
 *
 * 与后端 api/ai_suggestions.py 对齐：
 * - GET  /ai-suggestions/reports/{reportId}      列出某报告候选集（倒序）
 * - POST /ai-suggestions/reports/{reportId}      触发生成候选（profile_id 为 query 参数）
 * - POST /ai-suggestions/{id}/dry-run            批量 dry-run（放行才进沙箱，execute 未批准挂起）
 * - POST /ai-suggestions/{id}/adopt              一键采纳单候选入动作库
 *
 * 采纳会写入 custom_actions，故成功后失效 customActions 查询保持动作库列表新鲜。
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import apiClient from '@/lib/api-client';
import { queryKeys } from '@/lib/query-client';
import type {
  AISuggestion,
  AISuggestionListResponse,
  CustomAction,
  DryRunRequest,
  SuggestionDryRunResponse,
} from '@/types';

const AI_SUGGESTION_GENERATE_TIMEOUT_MS = 90_000;

/** 列出某报告的候选集（倒序，最新在前）；reportId 为空时禁用查询。 */
export function useReportSuggestions(reportId: number | null | undefined) {
  return useQuery({
    queryKey:
      reportId == null
        ? (['ai-suggestions', 'report', 'none'] as const)
        : queryKeys.aiSuggestions.byReport(reportId),
    enabled: reportId != null,
    queryFn: async () => {
      const response = await apiClient.get<AISuggestionListResponse>(
        `/ai-suggestions/reports/${reportId}`,
      );
      return response.data;
    },
  });
}

/** 触发"报告 → AI → 候选"生成并落库。profile_id 走 query 参数（对齐后端签名）。 */
export function useGenerateSuggestions() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async ({
      reportId,
      profileId,
      userPrompt,
      externalAiAcknowledged,
    }: {
      reportId: number;
      profileId?: string;
      userPrompt?: string;
      externalAiAcknowledged?: boolean;
    }) => {
      const trimmedPrompt = userPrompt?.trim();
      const response = await apiClient.post<AISuggestion>(
        `/ai-suggestions/reports/${reportId}`,
        {
          ...(trimmedPrompt ? { user_prompt: trimmedPrompt } : {}),
          external_ai_acknowledged: externalAiAcknowledged ?? false,
        },
        {
          params: profileId ? { profile_id: profileId } : undefined,
          timeout: AI_SUGGESTION_GENERATE_TIMEOUT_MS,
        },
      );
      return response.data;
    },
    onSuccess: (_data, variables) => {
      queryClient.invalidateQueries({
        queryKey: queryKeys.aiSuggestions.byReport(variables.reportId),
      });
    },
  });
}

/** 对一份建议的候选批量 dry-run；结果直接返回不落库（前端即时消费）。 */
export function useDryRunSuggestion() {
  return useMutation({
    mutationFn: async ({
      suggestionId,
      body,
    }: {
      suggestionId: number;
      body?: Partial<DryRunRequest>;
    }) => {
      const response = await apiClient.post<SuggestionDryRunResponse>(
        `/ai-suggestions/${suggestionId}/dry-run`,
        {
          approved_indices: body?.approved_indices ?? [],
          headless: body?.headless ?? true,
        },
      );
      return response.data;
    },
  });
}

/** 一键采纳单个候选为动作库条目；execute 档需 approved=true（§7 人在回路）。 */
export function useAdoptCandidate() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async ({
      suggestionId,
      index,
      name,
      description,
      approved,
      scope,
    }: {
      suggestionId: number;
      index: number;
      name: string;
      description?: string | null;
      approved?: boolean;
      scope?: 'global' | 'site' | string;
    }) => {
      const response = await apiClient.post<CustomAction>(`/ai-suggestions/${suggestionId}/adopt`, {
        index,
        name,
        description: description ?? null,
        approved: approved ?? false,
        scope,
      });
      return response.data;
    },
    onSuccess: () => {
      // 采纳落入 custom_actions，失效动作库列表
      queryClient.invalidateQueries({ queryKey: queryKeys.customActions.all });
    },
  });
}
