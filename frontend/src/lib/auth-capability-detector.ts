export type AuthMethod =
  | 'no_persistence'
  | 'official_api'
  | 'oauth2'
  | 'api_key'
  | 'browser_profile'
  | 'storage_state'
  | 'credentials'
  | string;

export interface AuthDetectionInput {
  url: string;
  keepLoggedIn?: boolean;
  hasCredentials?: boolean;
  browserProfileAvailable?: boolean;
  browserPersistenceAvailable?: boolean;
  storageStateAvailable?: boolean;
  probe?: AuthProbeEvidence;
}

export interface AuthProbeEvidence {
  hasOfficialApi?: boolean;
  supportsOAuth2?: boolean;
  supportsApiKey?: boolean;
  supportsBrowserProfile?: boolean;
  supportsStorageState?: boolean;
  storageStateVerified?: boolean;
  needsUserLogin?: boolean;
  confidence?: 'high' | 'medium' | 'low';
  evidence?: string[];
  recommendedMethod?: AuthMethod;
}

export interface AuthCapabilities {
  keepLoggedIn: boolean;
  hasOfficialApi: boolean;
  supportsOAuth2: boolean;
  supportsApiKey: boolean;
  supportsBrowserProfile: boolean;
  supportsStorageState: boolean;
  supportsCredentials: boolean;
  evidence: string[];
}

export interface AuthDetectionResult {
  method: AuthMethod;
  label: string;
  confidence: 'high' | 'medium' | 'low';
  reason: string;
}

const AUTH_METHOD_LABELS: Record<string, string> = {
  no_persistence: '未启用保持登录',
  official_api: '官方 API',
  oauth2: 'OAuth2（Access Token + Refresh Token）',
  api_key: 'API Key',
  browser_profile: 'Browser Profile（浏览器会话保持）',
  storage_state: 'Storage State（登录态快照）',
  credentials: '用户名/密码自动登录',
  email: '用户名/密码自动登录',
  github: 'GitHub OAuth',
  linuxdo: 'LinuxDo 网页登录',
  jwt: 'JWT Token',
  custom: '自定义认证',
};

export function formatAuthMethod(method: string | null | undefined): string {
  const normalized = (method || '').trim();
  if (!normalized) return '待检测';
  return AUTH_METHOD_LABELS[normalized] || normalized;
}

export function detectAuthCapabilities(input: AuthDetectionInput): AuthCapabilities {
  const url = (input.url || '').trim().toLowerCase();
  const keepLoggedIn = input.keepLoggedIn !== false;
  const browserPersistenceAvailable = input.browserPersistenceAvailable !== false;
  const hasProbeBrowserProfile = Object.prototype.hasOwnProperty.call(
    input.probe || {},
    'supportsBrowserProfile',
  );
  const hasProbeStorageState = Object.prototype.hasOwnProperty.call(
    input.probe || {},
    'supportsStorageState',
  );
  const supportsBrowserProfile =
    keepLoggedIn &&
    browserPersistenceAvailable &&
    (hasProbeBrowserProfile
      ? input.probe?.supportsBrowserProfile === true
      : input.browserProfileAvailable === true);
  const supportsStorageState =
    keepLoggedIn &&
    browserPersistenceAvailable &&
    (hasProbeStorageState
      ? input.probe?.supportsStorageState === true
      : input.storageStateAvailable !== false);
  const evidence: string[] = [];

  const hasOfficialApi =
    Boolean(input.probe?.hasOfficialApi) || /^https?:\/\/api\./.test(url) || /\/api(\/|$)/.test(url);
  const supportsOAuth2 =
    Boolean(input.probe?.supportsOAuth2) ||
    /\boauth\b|\/oauth2?\b|openid|\/authorize\b|\/token\b/.test(url);
  const supportsApiKey =
    Boolean(input.probe?.supportsApiKey) ||
    /api[-_]?key|apikey|x-api-key|access[_-]?key/.test(url);

  if (!keepLoggedIn) evidence.push('未勾选保持登录，跳过认证能力检测。');
  if (hasOfficialApi) evidence.push('URL 看起来是官方 API 入口。');
  if (supportsOAuth2) evidence.push('URL 中出现 OAuth/OpenID/authorize/token 特征。');
  if (supportsApiKey) evidence.push('URL 中出现 API Key 特征。');
  if (supportsBrowserProfile) evidence.push('后端声明可用 Browser Profile。');
  if (supportsStorageState) evidence.push('后端可用 Playwright Storage State 保存登录态。');
  if (input.hasCredentials) evidence.push('用户已填写凭证，可作为最后兜底。');
  if (input.probe?.evidence?.length) evidence.push(...input.probe.evidence);

  return {
    keepLoggedIn,
    hasOfficialApi,
    supportsOAuth2,
    supportsApiKey,
    supportsBrowserProfile,
    supportsStorageState,
    supportsCredentials: Boolean(input.hasCredentials),
    evidence,
  };
}

export function selectAuthStrategy(capabilities: AuthCapabilities): AuthDetectionResult {
  if (!capabilities.keepLoggedIn) {
    return {
      method: 'no_persistence',
      label: formatAuthMethod('no_persistence'),
      confidence: 'high',
      reason: '未勾选保持登录，本站点不会进行认证方式检测或登录态持久化。',
    };
  }

  if (capabilities.supportsOAuth2) {
    return {
      method: 'oauth2',
      label: formatAuthMethod('oauth2'),
      confidence: 'medium',
      reason: 'URL 中出现 OAuth/OpenID/authorize/token 特征，优先使用可刷新的令牌认证。',
    };
  }

  if (capabilities.supportsApiKey) {
    return {
      method: 'api_key',
      label: formatAuthMethod('api_key'),
      confidence: 'medium',
      reason: 'URL 中出现 API Key 特征，适合使用长期 API Key。',
    };
  }

  if (capabilities.supportsBrowserProfile) {
    return {
      method: 'browser_profile',
      label: formatAuthMethod('browser_profile'),
      confidence: 'medium',
      reason: capabilities.hasOfficialApi
        ? '检测到官方 API 线索，但未识别 OAuth2/API Key，需配置具体 API 认证方式；暂使用 Browser Profile 保持登录。'
        : '未发现 API/OAuth/API Key 特征，且后端支持 Browser Profile。',
    };
  }

  if (capabilities.supportsStorageState) {
    return {
      method: 'storage_state',
      label: formatAuthMethod('storage_state'),
      confidence: 'medium',
      reason: capabilities.hasOfficialApi
        ? '检测到官方 API 线索，但未识别 OAuth2/API Key；可尝试 Storage State，但需要手动登录并验证后才算保持登录成功。'
        : '未发现 API/OAuth/API Key 特征；可尝试 Playwright Storage State，需手动登录并通过状态校验后才算保存成功。',
    };
  }

  if (capabilities.supportsCredentials) {
    return {
      method: 'credentials',
      label: formatAuthMethod('credentials'),
      confidence: 'low',
      reason: capabilities.hasOfficialApi
        ? '检测到官方 API 线索，但未识别 OAuth2/API Key，需配置具体 API 认证方式；浏览器登录态不可用，回退到用户名/密码自动登录。'
        : '浏览器登录态不可用时，才回退到用户名/密码自动登录。',
    };
  }

  return {
    method: 'credentials',
    label: formatAuthMethod('credentials'),
    confidence: 'low',
    reason: '未检测到可持久化网页登录态，只能最后回退到用户名/密码自动登录。',
  };
}

export function detectAuthCapability(input: AuthDetectionInput): AuthDetectionResult {
  return selectAuthStrategy(detectAuthCapabilities(input));
}
