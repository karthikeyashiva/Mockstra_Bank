import { describe, expect, it } from 'vitest';
import {
  accountNumberSchema,
  cardPinSchema,
  evaluatePasswordStrength,
  mockIfscSchema,
  otpSchema,
  validateDobFields,
} from '@/utils/validation';

describe('validation schemas', () => {
  it('enforces locked 16-digit account number format', () => {
    expect(accountNumberSchema.safeParse('4829163750280001').success).toBe(true);
    expect(accountNumberSchema.safeParse('48291637502801').success).toBe(false);
    expect(accountNumberSchema.safeParse('482916375028ABCD').success).toBe(false);
  });

  it('enforces locked 11-char Mock IFSC format', () => {
    expect(mockIfscSchema.safeParse('MOCK0000001').success).toBe(true);
    expect(mockIfscSchema.safeParse('mock0000001').success).toBe(true); // trimmed + uppercased by schema
    expect(mockIfscSchema.safeParse('MOCK1000001').success).toBe(false);
    expect(mockIfscSchema.safeParse('MOCK001').success).toBe(false);
  });

  it('evaluates strong 12+ character password rules', () => {
    expect(evaluatePasswordStrength('short1!A').isStrong).toBe(false);
    expect(evaluatePasswordStrength('MockstraBank1!').isStrong).toBe(true);
    expect(evaluatePasswordStrength('MockstraBank1!').label).toBe('Strong');
  });

  it('validates 4-digit card PIN, 6-digit OTP, and DOB calendar validity', () => {
    expect(cardPinSchema.safeParse('4829').success).toBe(true);
    expect(cardPinSchema.safeParse('482').success).toBe(false);
    expect(otpSchema.safeParse('123456').success).toBe(true);
    expect(otpSchema.safeParse('12345').success).toBe(false);
    expect(validateDobFields('15', '08', '1998')).toBeNull();
    expect(validateDobFields('31', '02', '2000')).not.toBeNull();
  });
});
