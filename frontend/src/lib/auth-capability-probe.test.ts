import { describe, expect, it } from 'vitest';
import { normalizeAuthProbeResult } from './auth-capability-probe';

describe('auth capability probe', () => {
  it('normalizes backend probe result for detector input', () => {
    const result = normalizeAuthProbeResult({
      has_official_api: true,
      supports_oauth2: false,
      supports_api_key: true,
      supports_browser_profile: false,
      supports_storage_state: true,
      needs_user_login: true,
      confidence: 'medium',
      evidence: ['检测到 API Key 线索。'],
      recommended_method: 'api_key',
    });

    expect(result).toEqual({
      hasOfficialApi: true,
      supportsOAuth2: false,
      supportsApiKey: true,
      supportsBrowserProfile: false,
      supportsStorageState: true,
      needsUserLogin: true,
      confidence: 'medium',
      evidence: ['检测到 API Key 线索。'],
      recommendedMethod: 'api_key',
    });
  });
});
