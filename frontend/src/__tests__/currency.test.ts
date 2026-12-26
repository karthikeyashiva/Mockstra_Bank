import { describe, expect, it } from 'vitest';
import {
  calculateDenominationTotalPaise,
  createEmptyDenominationCounts,
  formatInrFromPaise,
  paiseToIndianWords,
} from '@/utils/currency';

describe('currency & Indian words utilities', () => {
  it('formats spec example 2000x1 + 500x2 + 100x3 = ₹3,300.00', () => {
    const counts = {
      ...createEmptyDenominationCounts(),
      2000: 1,
      500: 2,
      100: 3,
    };
    const total = calculateDenominationTotalPaise(counts);
    expect(total).toBe(330000);
    expect(formatInrFromPaise(total)).toBe('₹3,300.00');
    expect(paiseToIndianWords(total)).toBe('Three Thousand Three Hundred Rupees Only');
  });

  it('supports Indian numbering (Lakhs, Crores) and paise', () => {
    expect(paiseToIndianWords(0)).toBe('Zero Rupees Only');
    expect(paiseToIndianWords(100)).toBe('One Rupee Only');
    expect(paiseToIndianWords(10050)).toBe('One Hundred Rupees and Fifty Paise Only');
    expect(paiseToIndianWords(12_50_00_000)).toBe('Twelve Lakh Fifty Thousand Rupees Only');
    expect(paiseToIndianWords(1_00_00_00_000)).toBe('One Crore Rupees Only');
    expect(formatInrFromPaise(1_25_00_050)).toBe('₹1,25,000.50');
  });

  it('ignores optional ₹1 coin when includeOneRupee is false', () => {
    const counts = { ...createEmptyDenominationCounts(), 1: 7, 10: 2 };
    expect(calculateDenominationTotalPaise(counts, false)).toBe(2000);
    expect(calculateDenominationTotalPaise(counts, true)).toBe(2700);
  });
});
