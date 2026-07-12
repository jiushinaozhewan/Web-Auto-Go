import { format } from 'date-fns';

const TIMEZONE_PATTERN = /(?:Z|[+-]\d{2}:?\d{2})$/i;

export function parseBackendDateTime(value: string): Date | null {
  const trimmed = value.trim();
  if (!trimmed) {
    return null;
  }

  const normalized = trimmed.includes(' ') ? trimmed.replace(' ', 'T') : trimmed;
  const dateText = TIMEZONE_PATTERN.test(normalized) ? normalized : `${normalized}Z`;
  const date = new Date(dateText);

  return Number.isNaN(date.getTime()) ? null : date;
}

export function formatBackendDateTime(value: string): string {
  const date = parseBackendDateTime(value);
  return date ? format(date, 'yyyy-MM-dd HH:mm:ss') : value;
}
