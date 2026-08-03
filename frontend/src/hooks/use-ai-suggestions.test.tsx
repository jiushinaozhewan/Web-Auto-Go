// @vitest-environment happy-dom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import apiClient from '@/lib/api-client';
import { useAdoptCandidate, useGenerateSuggestions } from './use-ai-suggestions';

vi.mock('@/lib/api-client', () => ({
  default: {
    get: vi.fn(),
    post: vi.fn(),
  },
}));

function createWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });
  return function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
  };
}

afterEach(() => {
  vi.clearAllMocks();
});

describe('useGenerateSuggestions', () => {
  it('uses an AI-generation timeout longer than the backend default wait', async () => {
    vi.mocked(apiClient.post).mockResolvedValue({
      data: {
        id: 1,
        report_id: 7,
        profile_id: 'online_light',
        model_name: 'm',
        candidates: [],
        used_tokens: 0,
      },
    });

    const { result } = renderHook(() => useGenerateSuggestions(), { wrapper: createWrapper() });

    await act(async () => {
      await result.current.mutateAsync({ reportId: 7 });
    });

    expect(apiClient.post).toHaveBeenCalledWith(
      '/ai-suggestions/reports/7',
      { external_ai_acknowledged: false },
      expect.objectContaining({ timeout: 90000 }),
    );
  });

  it('sends the user action goal when generating suggestions', async () => {
    vi.mocked(apiClient.post).mockResolvedValue({
      data: {
        id: 1,
        report_id: 7,
        profile_id: 'online_light',
        model_name: 'm',
        candidates: [],
        used_tokens: 0,
      },
    });

    const { result } = renderHook(() => useGenerateSuggestions(), { wrapper: createWrapper() });

    await act(async () => {
      await result.current.mutateAsync({
        reportId: 7,
        userPrompt: '点击视频并播放',
        externalAiAcknowledged: true,
      });
    });

    expect(apiClient.post).toHaveBeenCalledWith(
      '/ai-suggestions/reports/7',
      { user_prompt: '点击视频并播放', external_ai_acknowledged: true },
      expect.objectContaining({ timeout: 90000 }),
    );
  });
});

describe('useAdoptCandidate', () => {
  it('sends the selected adoption scope', async () => {
    vi.mocked(apiClient.post).mockResolvedValue({
      data: {
        id: 3,
        name: '播放视频',
        type_key: 'play_video',
        scope: 'global',
        site_id: null,
        actions: [],
        enabled: true,
        is_system: false,
      },
    });

    const { result } = renderHook(() => useAdoptCandidate(), { wrapper: createWrapper() });

    await act(async () => {
      await result.current.mutateAsync({
        suggestionId: 9,
        index: 1,
        name: '播放视频',
        description: '来自 AI',
        approved: true,
        scope: 'global',
      });
    });

    expect(apiClient.post).toHaveBeenCalledWith('/ai-suggestions/9/adopt', {
      index: 1,
      name: '播放视频',
      description: '来自 AI',
      approved: true,
      scope: 'global',
    });
  });
});
