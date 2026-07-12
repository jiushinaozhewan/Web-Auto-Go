/**
 * API 客户端配置
 *
 * 统一的 axios 实例，配置了基础 URL、请求拦截器、响应拦截器等。
 */
import axios, { AxiosError } from 'axios';

function resolveApiBaseUrl(): string {
  const raw = (import.meta.env.VITE_API_BASE_URL || '').toString().trim();
  const isTauri =
    typeof window !== 'undefined' &&
    typeof window.location !== 'undefined' &&
    window.location.protocol === 'tauri:';

  // 桌面端没有 Vite 的 /api 代理；若未配置环境变量则默认指向 sidecar 后端。
  if (!raw) {
    return isTauri ? 'http://127.0.0.1:8000/api' : '/api';
  }

  // 兼容：部分 Windows WebView 环境下 localhost 可能优先解析到 IPv6（::1），
  // 而后端 sidecar 默认监听 127.0.0.1，导致 Network Error。
  if (isTauri) {
    return raw
      .replace(/^http:\/\/localhost(?=[:/]|$)/i, 'http://127.0.0.1')
      .replace(/^https:\/\/localhost(?=[:/]|$)/i, 'https://127.0.0.1')
      .replace(/\/$/, '');
  }

  return raw.replace(/\/$/, '');
}

// API 基础 URL
const BASE_URL = resolveApiBaseUrl();
const API_KEY = (import.meta.env.VITE_API_KEY || '').toString().trim();

// 创建 axios 实例
export const apiClient = axios.create({
  baseURL: BASE_URL,
  timeout: 30000,
  headers: {
    'Content-Type': 'application/json',
    ...(API_KEY ? { 'X-API-Key': API_KEY } : {}),
  },
});

// 请求拦截器
apiClient.interceptors.request.use(
  (config) => {
    // 可以在这里添加 token
    // const token = localStorage.getItem('token');
    // if (token) {
    //   config.headers.Authorization = `Bearer ${token}`;
    // }
    return config;
  },
  (error) => {
    return Promise.reject(error);
  },
);

// 响应拦截器
apiClient.interceptors.response.use(
  (response) => {
    return response;
  },
  (error: AxiosError) => {
    // 统一错误处理
    if (error.response) {
      const { status, data } = error.response;

      // 处理不同的错误状态码
      switch (status) {
        case 401:
          // 未授权，可以跳转到登录页
          console.error('未授权，请登录');
          break;
        case 403:
          console.error('没有权限访问');
          break;
        case 404:
          console.error('请求的资源不存在');
          break;
        case 500:
          console.error('服务器错误');
          break;
        default:
          console.error('请求失败', data);
      }
    } else if (error.request) {
      // 请求已发送，但没有收到响应
      console.error('网络错误，请检查网络连接');
    } else {
      // 发送请求时出了点问题
      console.error('请求配置错误', error.message);
    }

    return Promise.reject(error);
  },
);

export default apiClient;
