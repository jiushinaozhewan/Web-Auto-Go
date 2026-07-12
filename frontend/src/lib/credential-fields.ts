export type CredentialFieldValues = {
  username?: string;
  password?: string;
};

export const COMMON_CREDENTIAL_FIELDS = [
  {
    key: 'username',
    variable: '${username}',
    label: '账号',
    placeholder: '邮箱、手机号或用户名',
    type: 'text',
  },
  {
    key: 'password',
    variable: '${password}',
    label: '密码',
    placeholder: '登录密码',
    type: 'password',
  },
] as const;

export function credentialsToFieldValues(credentials: unknown): CredentialFieldValues {
  const source =
    credentials && typeof credentials === 'object' && !Array.isArray(credentials)
      ? (credentials as Record<string, unknown>)
      : {};

  return {
    username: source.username == null ? '' : String(source.username),
    password: source.password == null ? '' : String(source.password),
  };
}

export function buildCredentialsFromFields(
  values: CredentialFieldValues,
  baseCredentials: Record<string, unknown> = {},
): Record<string, unknown> {
  return {
    ...baseCredentials,
    username: values.username ?? '',
    password: values.password ?? '',
  };
}
