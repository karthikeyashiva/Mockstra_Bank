/**
 * Integer-paise currency formatting and Indian English number-to-words engine.
 * Never uses floating-point arithmetic for monetary totals.
 */

import { DENOMINATION_VALUES_RUPEES, type DenominationCounts, type DenominationRupee } from '@/types';

const ONES = [
  '',
  'One',
  'Two',
  'Three',
  'Four',
  'Five',
  'Six',
  'Seven',
  'Eight',
  'Nine',
  'Ten',
  'Eleven',
  'Twelve',
  'Thirteen',
  'Fourteen',
  'Fifteen',
  'Sixteen',
  'Seventeen',
  'Eighteen',
  'Nineteen',
];

const TENS = [
  '',
  '',
  'Twenty',
  'Thirty',
  'Forty',
  'Fifty',
  'Sixty',
  'Seventy',
  'Eighty',
  'Ninety',
];

function twoDigitToWords(n: number): string {
  if (n < 20) return ONES[n];
  const tensPart = TENS[Math.floor(n / 10)];
  const onesPart = ONES[n % 10];
  return onesPart ? `${tensPart} ${onesPart}` : tensPart;
}

function threeDigitToWords(n: number): string {
  const hundreds = Math.floor(n / 100);
  const remainder = n % 100;
  const parts: string[] = [];
  if (hundreds > 0) parts.push(`${ONES[hundreds]} Hundred`);
  if (remainder > 0) parts.push(twoDigitToWords(remainder));
  return parts.join(' ');
}

function integerToIndianWords(num: number): string {
  if (!Number.isInteger(num) || num < 0) return '';
  if (num === 0) return 'Zero';

  const parts: string[] = [];
  const crores = Math.floor(num / 10_000_000);
  let remainder = num % 10_000_000;

  if (crores > 0) {
    parts.push(`${crores >= 100 ? integerToIndianWords(crores) : twoDigitToWords(crores)} Crore`);
  }

  const lakhs = Math.floor(remainder / 100_000);
  remainder %= 100_000;
  if (lakhs > 0) parts.push(`${twoDigitToWords(lakhs)} Lakh`);

  const thousands = Math.floor(remainder / 1_000);
  remainder %= 1_000;
  if (thousands > 0) parts.push(`${twoDigitToWords(thousands)} Thousand`);

  if (remainder > 0) parts.push(threeDigitToWords(remainder));

  return parts.join(' ');
}

/**
 * Convert integer paise into Indian English words.
 * Examples:
 * - 330000 -> "Three Thousand Three Hundred Rupees Only"
 * - 10050  -> "One Hundred Rupees and Fifty Paise Only"
 */
export function paiseToIndianWords(paise: number): string {
  if (!Number.isSafeInteger(paise) || paise < 0) return 'Zero Rupees Only';
  const rupees = Math.floor(paise / 100);
  const remainingPaise = paise % 100;

  if (rupees === 0 && remainingPaise === 0) return 'Zero Rupees Only';

  const rupeeUnit = rupees === 1 ? 'Rupee' : 'Rupees';
  const paiseUnit = remainingPaise === 1 ? 'Paisa' : 'Paise';

  if (rupees > 0 && remainingPaise === 0) {
    return `${integerToIndianWords(rupees)} ${rupeeUnit} Only`;
  }
  if (rupees === 0 && remainingPaise > 0) {
    return `${integerToIndianWords(remainingPaise)} ${paiseUnit} Only`;
  }
  return `${integerToIndianWords(rupees)} ${rupeeUnit} and ${integerToIndianWords(remainingPaise)} ${paiseUnit} Only`;
}

/** Format integer paise into Indian grouping string with rupee sign (e.g. "₹1,25,000.50"). */
export function formatInrFromPaise(paise: number, showSymbol = true): string {
  const safePaise = Number.isSafeInteger(paise) ? paise : 0;
  const negative = safePaise < 0;
  const absPaise = Math.abs(safePaise);
  const rupees = Math.floor(absPaise / 100);
  const rem = absPaise % 100;
  const formattedRupees = rupees.toLocaleString('en-IN');
  const formatted = `${formattedRupees}.${String(rem).padStart(2, '0')}`;
  const prefix = `${negative ? '-' : ''}${showSymbol ? '₹' : ''}`;
  return `${prefix}${formatted}`;
}

export function createEmptyDenominationCounts(): DenominationCounts {
  return {
    2000: 0,
    500: 0,
    200: 0,
    100: 0,
    50: 0,
    20: 0,
    10: 0,
    5: 0,
    1: 0,
  };
}

/** Calculate exact integer paise total from denomination counts. */
export function calculateDenominationTotalPaise(
  counts: Partial<Record<DenominationRupee, number>>,
  includeOneRupee = false
): number {
  let totalPaise = 0;
  for (const denom of DENOMINATION_VALUES_RUPEES) {
    if (denom === 1 && !includeOneRupee) continue;
    const count = counts[denom] ?? 0;
    if (!Number.isInteger(count) || count < 0) continue;
    totalPaise += denom * 100 * count;
  }
  return totalPaise;
}
