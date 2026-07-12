import apiClient from './api-client';
import type { AuthMethod, AuthProbeEvidence } from './auth-capability-detector';

export interface BackendAuthProbeResult {
  has_official_api?: boolean;
  supports_oauth2?: boolean;
  supports_api_key?: boolean;
  supports_browser_profile?: boolean;
  supports_storage_state?: boolean;
  needs_user_login?: boolean;
  confidence?: 'high' | 'medium' | 'low';
  evidence?: string[];
  recommended_method?: AuthMethod;
}

export function normalizeAuthProbeResult(result: BackendAuthProbeResult): AuthProbeEvidence {
  return {
    hasOfficialApi: Boolean(result.has_official_api),
    supportsOAuth2: Boolean(result.supports_oauth2),
    supportsApiKey: Boolean(result.supports_api_key),
    supportsBrowserProfile: Boolean(result.supports_browser_profile),
    supportsStorageState: Boolean(result.supports_storage_state),
    needsUserLogin: Boolean(result.needs_user_login),
    confidence: result.confidence,
    evidence: result.evidence || [],
    recommendedMethod: result.recommended_method,
  };
}

export async function probeAuthCapabilities(
  url: string,
  keepLoggedIn: boolean,
  options?: { signal?: AbortSignal },
): Promise<AuthProbeEvidence> {
  const response = await apiClient.post<BackendAuthProbeResult>(
    '/sites/auth-capabilities/probe',
    {
      url,
      keep_logged_in: keepLoggedIn,
    },
    { signal: options?.signal },
  );
  return normalizeAuthProbeResult(response.data);
}
