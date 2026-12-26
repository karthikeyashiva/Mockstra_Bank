/** Date formatting, validation, and age calculation helpers. */

export function getTodayIsoDate(): string {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, '0');
  const d = String(now.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

export function isoToDmy(iso: string): { day: string; month: string; year: string } {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  if (!match) return { day: '', month: '', year: '' };
  return { year: match[1], month: match[2], day: match[3] };
}

export function dmyToIso(day: string, month: string, year: string): string | null {
  if (!/^\d{1,2}$/.test(day) || !/^\d{1,2}$/.test(month) || !/^\d{4}$/.test(year)) {
    return null;
  }
  const d = Number(day);
  const m = Number(month);
  const y = Number(year);
  if (y < 1900 || y > new Date().getFullYear() || m < 1 || m > 12 || d < 1 || d > 31) {
    return null;
  }
  const candidate = new Date(Date.UTC(y, m - 1, d));
  if (
    candidate.getUTCFullYear() !== y ||
    candidate.getUTCMonth() !== m - 1 ||
    candidate.getUTCDate() !== d
  ) {
    return null;
  }
  return `${y}-${String(m).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
}

export function formatIsoDateDisplay(iso: string): string {
  const { day, month, year } = isoToDmy(iso);
  if (!day) return iso;
  return `${day} / ${month} / ${year}`;
}

export function formatTimestampDisplay(isoTimestamp: string): string {
  const date = new Date(isoTimestamp);
  if (Number.isNaN(date.getTime())) return isoTimestamp;
  return date.toLocaleString('en-IN', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export function calculateAgeFromIso(isoDob: string): number | null {
  const { day, month, year } = isoToDmy(isoDob);
  if (!day) return null;
  const now = new Date();
  let age = now.getFullYear() - Number(year);
  const mDiff = now.getMonth() + 1 - Number(month);
  if (mDiff < 0 || (mDiff === 0 && now.getDate() < Number(day))) age -= 1;
  return age >= 0 ? age : null;
}
