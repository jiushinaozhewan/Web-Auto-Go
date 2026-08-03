/**
 * TanStack Query Provider 配置
 *
 * 配置全局 QueryClient，包括默认选项、缓存策略等。
 */
import { QueryClient } from '@tanstack/react-query';

/**
 * 创建 QueryClient 实例
 */
export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      // 默认查询选项
      staleTime: 5 * 60 * 1000, // 5 分钟内数据被认为是新鲜的
      gcTime: 10 * 60 * 1000, // 缓存时间 10 分钟
      retry: 1, // 失败后重试 1 次
      refetchOnWindowFocus: false, // 窗口获得焦点时不自动重新获取数据
      refetchOnReconnect: true, // 网络重连时重新获取数据
    },
    mutations: {
      // 默认 mutation 选项
      retry: 0, // mutation 失败后不重试
    },
  },
});

/**
 * Query keys 工厂函数
 *
 * 统一管理所有 query key，避免硬编码和拼写错误。
 */
export const queryKeys = {
  // 站点相关
  sites: {
    all: ['sites'] as const,
    detail: (id: number) => ['sites', id] as const,
    logs: (id: number) => ['sites', id, 'logs'] as const,
  },

  // 日志相关
  logs: {
    all: ['logs'] as const,
    bySite: (siteId: number) => ['logs', 'site', siteId] as const,
    detail: (id: number) => ['logs', id] as const,
  },

  // 执行相关
  execution: {
    status: (siteId: number) => ['execution', 'status', siteId] as const,
  },

  // 模板相关
  templates: {
    all: ['templates'] as const,
    detail: (id: number) => ['templates', id] as const,
  },

  captcha: {
    strategies: ['captcha', 'strategies'] as const,
  },

  settings: {
    ai: ['settings', 'ai'] as const,
    app: ['settings', 'app'] as const,
  },

  customActions: {
    all: ['custom-actions'] as const,
    detail: (id: number) => ['custom-actions', id] as const,
  },

  diagnosisReports: {
    all: ['diagnosis-reports'] as const,
    list: (siteId?: number) =>
      siteId == null
        ? (['diagnosis-reports', 'list'] as const)
        : (['diagnosis-reports', 'list', 'site', siteId] as const),
    detail: (id: number) => ['diagnosis-reports', id] as const,
  },

  // AI 建议候选（Phase 2 · §7）：按报告聚合候选集
  aiSuggestions: {
    all: ['ai-suggestions'] as const,
    byReport: (reportId: number) => ['ai-suggestions', 'report', reportId] as const,
    detail: (id: number) => ['ai-suggestions', id] as const,
  },
} as const;
