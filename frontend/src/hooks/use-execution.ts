/**
 * 执行相关的 hooks
 *
 * 使用 TanStack Query 和自定义逻辑管理站点执行、SSE 流等。
 */
import { useMutation, useQueryClient, useQuery } from '@tanstack/react-query';
import apiClient from '@/lib/api-client';
import { queryKeys } from '@/lib/query-client';
import { useState, useEffect, useRef, useCallback } from 'react';

function resolveApiBaseUrl(): string {
  const raw = (import.meta.env.VITE_API_BASE_URL || '').toString().trim();
  const isTauri =
    typeof window !== 'undefined' &&
    typeof window.location !== 'undefined' &&
    window.location.protocol === 'tauri:';

  if (!raw) return isTauri ? 'http://127.0.0.1:8000/api' : '/api';

  if (isTauri) {
    return raw
      .replace(/^http:\/\/localhost(?=[:/]|$)/i, 'http://127.0.0.1')
      .replace(/^https:\/\/localhost(?=[:/]|$)/i, 'https://127.0.0.1')
      .replace(/\/$/, '');
  }

  return raw.replace(/\/$/, '');
}

function withApiKey(url: string): string {
  const key = (import.meta.env.VITE_API_KEY || '').toString().trim();
  if (!key) return url;
  const sep = url.includes('?') ? '&' : '?';
  return `${url}${sep}api_key=${encodeURIComponent(key)}`;
}

// ============================================================================
// Types
// ============================================================================

export interface ExecutionResult {
  status: string;
  message: string;
  duration: number;
  logs: string[];
  log_id: number;
  artifacts: Record<string, string>;
  execution_result?: Record<string, any>;
  execution_results?: Array<Record<string, any>>;
}

export interface PickSuggestion {
  selector: string;
  tag?: string;
  text?: string;
  editable: boolean;
  image_src?: string;
  suggested_actions: Array<Record<string, any>>;
  window?: Record<string, any>;
  frame?: Record<string, any>;
  frame_url?: string;
  frame_name?: string;
  frame_index?: number;
}

// ============================================================================
// Mutation Hooks
// ============================================================================

/**
 * 立即执行站点任务
 */
export function useExecuteSite() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async ({ siteId, testMode = false }: { siteId: number; testMode?: boolean }) => {
      // 后端 API 路径: /api/sites/{site_id}/execute?test_mode=true
      const response = await apiClient.post<ExecutionResult>(`/sites/${siteId}/execute`, null, {
        params: { test_mode: testMode },
      });
      return response.data;
    },
    onSuccess: (_, variables) => {
      // 执行完成后，刷新站点日志
      queryClient.invalidateQueries({ queryKey: queryKeys.sites.logs(variables.siteId) });
      queryClient.invalidateQueries({ queryKey: queryKeys.logs.all });
    },
  });
}

/**
 * 取消站点执行
 */
export function useCancelExecution() {
  return useMutation({
    mutationFn: async (siteId: number) => {
      // 后端路由：/api/sites/{site_id}/cancel
      const response = await apiClient.post(`/sites/${siteId}/cancel`);
      return response.data;
    },
  });
}

/**
 * 获取执行状态
 */
export function useExecutionStatus(siteId: number) {
  return useQuery({
    queryKey: queryKeys.execution.status(siteId),
    queryFn: async () => {
      // 后端路由：/api/sites/{site_id}/status
      const response = await apiClient.get(`/sites/${siteId}/status`);
      return response.data;
    },
    enabled: !!siteId,
    refetchInterval: 3000, // 每 3 秒刷新一次状态
  });
}

// ============================================================================
// SSE Hooks
// ============================================================================

/**
 * 流式执行 hook（使用 SSE）
 */
export function useExecuteStream(siteId: number, testMode = true) {
  const [logs, setLogs] = useState<string[]>([]);
  const [result, setResult] = useState<ExecutionResult | null>(null);
  const [isConnected, setIsConnected] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const eventSourceRef = useRef<EventSource | null>(null);
  const queryClient = useQueryClient();

  const connect = useCallback(() => {
    if (eventSourceRef.current) {
      eventSourceRef.current.close();
    }

    setLogs([]);
    setResult(null);
    setError(null);
    setIsConnected(true);

    // 后端路由在 /api/sites/{site_id}/execute/stream
    const url = withApiKey(
      `${resolveApiBaseUrl()}/sites/${siteId}/execute/stream?test_mode=${testMode}`,
    );
    const eventSource = new EventSource(url);
    eventSourceRef.current = eventSource;

    eventSource.addEventListener('meta', (e) => {
      const data = JSON.parse(e.data);
      console.log('Meta:', data);
    });

    eventSource.addEventListener('log', (e) => {
      const data = JSON.parse(e.data);
      setLogs((prev) => [...prev, data.message]);
    });

    eventSource.addEventListener('done', (e) => {
      const data = JSON.parse(e.data);
      setResult(data);
      setIsConnected(false);
      eventSource.close();

      // 刷新缓存
      queryClient.invalidateQueries({ queryKey: queryKeys.sites.logs(siteId) });
      queryClient.invalidateQueries({ queryKey: queryKeys.logs.all });
    });

    eventSource.addEventListener('ping', () => {
      // 心跳，保持连接
    });

    eventSource.onerror = () => {
      setError('连接断开');
      setIsConnected(false);
      eventSource.close();
    };
  }, [siteId, testMode, queryClient]);

  const disconnect = useCallback(() => {
    if (eventSourceRef.current) {
      eventSourceRef.current.close();
      eventSourceRef.current = null;
    }
    setIsConnected(false);
  }, []);

  // 组件卸载时关闭连接
  useEffect(() => {
    return () => {
      disconnect();
    };
  }, [disconnect]);

  return {
    logs,
    result,
    isConnected,
    error,
    connect,
    disconnect,
  };
}

/**
 * 元素拾取 hook（使用 SSE）
 */
export function usePickStream(siteId: number) {
  const [logs, setLogs] = useState<string[]>([]);
  const [pickResult, setPickResult] = useState<PickSuggestion | null>(null);
  const [result, setResult] = useState<ExecutionResult | null>(null);
  const [logId, setLogId] = useState<number | null>(null);
  const [isConnected, setIsConnected] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const eventSourceRef = useRef<EventSource | null>(null);
  const queryClient = useQueryClient();

  const connect = useCallback((durationMs?: number) => {
    if (eventSourceRef.current) {
      eventSourceRef.current.close();
    }

    setLogs([]);
    setPickResult(null);
    setResult(null);
    setLogId(null);
    setError(null);
    setIsConnected(true);

    // 后端路由：/api/sites/{site_id}/pick/stream
    // duration_ms：用于控制“拾取模式”最长运行时间（避免浏览器/后台无限挂起）。
    const params = new URLSearchParams();
    if (durationMs) params.set('duration_ms', String(durationMs));
    const query = params.toString();
    const url = withApiKey(
      `${resolveApiBaseUrl()}/sites/${siteId}/pick/stream${query ? `?${query}` : ''}`,
    );
    const eventSource = new EventSource(url);
    eventSourceRef.current = eventSource;

    eventSource.onopen = () => {
      setLogs((prev) => [...prev, '✅ 实时日志连接已打开']);
    };

    eventSource.addEventListener('meta', (e) => {
      try {
        const data = JSON.parse(e.data);
        if (typeof data.log_id === 'number') setLogId(data.log_id);
      } catch {
        // ignore
      }
    });

    eventSource.addEventListener('log', (e) => {
      try {
        const data = JSON.parse(e.data);
        if (typeof data.message === 'string') setLogs((prev) => [...prev, data.message]);
      } catch {
        // ignore
      }
    });

    eventSource.addEventListener('pick_result', (e) => {
      try {
        const data = JSON.parse(e.data);
        setPickResult(data);
      } catch {
        // ignore
      }
    });

    eventSource.addEventListener('done', (e) => {
      try {
        const data = JSON.parse(e.data);
        setResult(data);
        if (typeof data.log_id === 'number') setLogId(data.log_id);
      } catch {
        // ignore
      } finally {
        setIsConnected(false);
        eventSource.close();
      }

      // 刷新缓存
      queryClient.invalidateQueries({ queryKey: queryKeys.sites.logs(siteId) });
      queryClient.invalidateQueries({ queryKey: queryKeys.logs.all });
      queryClient.invalidateQueries({ queryKey: queryKeys.sites.all });
    });

    eventSource.addEventListener('ping', () => {
      // 心跳
    });

    eventSource.onerror = () => {
      setLogs((prev) => [
        ...prev,
        '❌ 实时日志连接异常（可在浏览器 Network 里查看该请求是否 200/是否返回 text/event-stream）',
      ]);
      setError('连接断开');
      setIsConnected(false);
      eventSource.close();
    };
  }, [siteId, queryClient]);

  const disconnect = useCallback(() => {
    if (eventSourceRef.current) {
      eventSourceRef.current.close();
      eventSourceRef.current = null;
    }
    setIsConnected(false);
  }, []);

  useEffect(() => {
    return () => {
      disconnect();
    };
  }, [disconnect]);

  return {
    logs,
    pickResult,
    result,
    logId,
    isConnected,
    error,
    connect,
    disconnect,
  };
}
