import { describe, expect, it } from 'vitest';
import {
  detectAuthCapabilities,
  detectAuthCapability,
  formatAuthMethod,
  selectAuthStrategy,
  type AuthDetectionInput,
} from './auth-capability-detector';

describe('auth capability detector', () => {
  it('skips auth detection when persistent login is disabled', () => {
    const result = detectAuthCapability({
      url: 'https://accounts.example.com/oauth/authorize',
      keepLoggedIn: false,
    });

    expect(result.method).toBe('no_persistence');
    expect(result.label).toBe('未启用保持登录');
  });

  it('keeps official API as a capability instead of a final login method', () => {
    const capabilities = detectAuthCapabilities({
      url: 'https://api.example.com/v1/login',
      keepLoggedIn: true,
    });
    const result = selectAuthStrategy(capabilities);

    expect(capabilities.hasOfficialApi).toBe(true);
    expect(result.method).toBe('storage_state');
    expect(result.reason).toContain('官方 API');
    expect(result.reason).toContain('需要手动登录并验证');
  });

  it('falls back to browser profile when official API auth details are not detected', () => {
    const result = detectAuthCapability({
      url: 'https://api.example.com/v1/login',
      keepLoggedIn: true,
      browserProfileAvailable: true,
    });

    expect(result.method).toBe('browser_profile');
    expect(result.reason).toContain('官方 API');
    expect(result.reason).toContain('需配置');
    expect(result.reason).toContain('Browser Profile');
  });

  it('falls back to credentials when official API auth details and browser persistence are unavailable', () => {
    const result = detectAuthCapability({
      url: 'https://api.example.com/v1/login',
      keepLoggedIn: true,
      browserPersistenceAvailable: false,
      hasCredentials: true,
    });

    expect(result.method).toBe('credentials');
    expect(result.reason).toContain('官方 API');
    expect(result.reason).toContain('需配置');
    expect(result.reason).toContain('用户名/密码');
  });

  it('selects OAuth2 inside the official API family when OAuth endpoints are visible', () => {
    const result = detectAuthCapability({
      url: 'https://accounts.example.com/oauth/authorize',
      keepLoggedIn: true,
    });

    expect(result.method).toBe('oauth2');
    expect(result.label).toBe('OAuth2（Access Token + Refresh Token）');
  });

  it('detects API Key hints before browser automation fallback', () => {
    const result = detectAuthCapability({
      url: 'https://example.com/docs/api-key',
      keepLoggedIn: true,
    });

    expect(result.method).toBe('api_key');
    expect(result.label).toBe('API Key');
  });

  it('uses backend probe evidence before URL-only heuristics', () => {
    const result = detectAuthCapability({
      url: 'https://example.com/login',
      keepLoggedIn: true,
      probe: {
        supportsApiKey: true,
        evidence: ['后端探测到 API Key 文档线索。'],
        confidence: 'medium',
      },
    });

    expect(result.method).toBe('api_key');
    expect(result.reason).toContain('API Key');
  });

  it('respects backend probe evidence when storage state is unavailable', () => {
    const result = detectAuthCapability({
      url: 'https://example.com/login',
      keepLoggedIn: true,
      probe: {
        supportsStorageState: false,
        evidence: ['后端暂不能写入 Storage State 目录。'],
      },
    });

    expect(result.method).toBe('credentials');
  });

  it('falls back to storage state for ordinary web login pages when browser profile is unavailable', () => {
    const result = detectAuthCapability({
      url: 'https://example.com/login',
      keepLoggedIn: true,
    });

    expect(result.method).toBe('storage_state');
    expect(result.label).toBe('Storage State（登录态快照）');
  });

  it('uses browser profile only when that backend capability is available', () => {
    const result = detectAuthCapability({
      url: 'https://example.com/login',
      keepLoggedIn: true,
      browserProfileAvailable: true,
    });

    expect(result.method).toBe('browser_profile');
  });

  it('uses credentials only when browser persistence is not available', () => {
    const input: AuthDetectionInput = {
      url: 'https://example.com/login',
      keepLoggedIn: true,
      browserPersistenceAvailable: false,
      hasCredentials: true,
    };

    const result = detectAuthCapability(input);

    expect(result.method).toBe('credentials');
    expect(result.label).toBe('用户名/密码自动登录');
  });

  it('formats legacy login method values for existing sites', () => {
    expect(formatAuthMethod('email')).toBe('用户名/密码自动登录');
    expect(formatAuthMethod('github')).toBe('GitHub OAuth');
    expect(formatAuthMethod('browser_profile')).toBe('Browser Profile（浏览器会话保持）');
  });
});
