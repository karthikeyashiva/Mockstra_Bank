/** Shared Zod validation schemas & password-strength evaluator. */

import { z } from 'zod';
import { dmyToIso } from './dates';

export const ACCOUNT_NUMBER_REGEX = /^\d{16}$/;
export const MOCK_IFSC_REGEX = /^[A-Z]{4}0\d{6}$/;
export const OTP_6_DIGIT_REGEX = /^\d{6}$/;
export const CARD_PIN_4_DIGIT_REGEX = /^\d{4}$/;

export interface PasswordStrengthResult {
  score: 0 | 1 | 2 | 3 | 4;
  label: 'Weak' | 'Fair' | 'Good' | 'Strong';
  checks: {
    minLength: boolean;
    uppercase: boolean;
    lowercase: boolean;
    number: boolean;
    special: boolean;
  };
  isStrong: boolean;
}

export function evaluatePasswordStrength(password: string): PasswordStrengthResult {
  const checks = {
    minLength: password.length >= 12,
    uppercase: /[A-Z]/.test(password),
    lowercase: /[a-z]/.test(password),
    number: /\d/.test(password),
    special: /[^A-Za-z0-9]/.test(password),
  };
  const passed = Object.values(checks).filter(Boolean).length;
  const isStrong = passed === 5;
  let score: 0 | 1 | 2 | 3 | 4 = 0;
  let label: PasswordStrengthResult['label'] = 'Weak';
  if (passed >= 5) {
    score = 4;
    label = 'Strong';
  } else if (passed === 4) {
    score = 3;
    label = 'Good';
  } else if (passed >= 2) {
    score = 2;
    label = 'Fair';
  } else if (passed === 1) {
    score = 1;
    label = 'Weak';
  }
  return { score, label, checks, isStrong };
}

export const strongPasswordSchema = z
  .string()
  .min(12, 'Password must be at least 12 characters.')
  .regex(/[A-Z]/, 'Include at least one uppercase letter.')
  .regex(/[a-z]/, 'Include at least one lowercase letter.')
  .regex(/\d/, 'Include at least one number.')
  .regex(/[^A-Za-z0-9]/, 'Include at least one special character.');

export const emailSchema = z
  .string()
  .trim()
  .toLowerCase()
  .email('Enter a valid email address.');

export const addressSchema = z.object({
  houseNumber: z.string().trim().min(1, 'House number is required.'),
  streetArea: z.string().trim().min(1, 'Street / Area is required.'),
  city: z.string().trim().min(1, 'City is required.'),
  district: z.string().trim().min(1, 'District is required.'),
  state: z.string().trim().min(1, 'State is required.'),
});

export const accountNumberSchema = z
  .string()
  .trim()
  .regex(ACCOUNT_NUMBER_REGEX, 'Account number must be exactly 16 numeric digits.');

export const mockIfscSchema = z
  .string()
  .trim()
  .toUpperCase()
  .regex(MOCK_IFSC_REGEX, 'IFSC code must be 11 uppercase characters (e.g. MOCK0000001).');

export const cardPinSchema = z
  .string()
  .regex(CARD_PIN_4_DIGIT_REGEX, 'Card PIN must be exactly 4 numeric digits.');

export const otpSchema = z
  .string()
  .regex(OTP_6_DIGIT_REGEX, 'OTP must be exactly 6 numeric digits.');

export function validateDobFields(day: string, month: string, year: string): string | null {
  if (!day || !month || !year) return 'Date of birth (DD/MM/YYYY) is required.';
  const iso = dmyToIso(day, month, year);
  if (!iso) return 'Enter a valid calendar date of birth.';
  return null;
}

export function maskAccountNumber(acct: string): string {
  if (!acct || acct.length < 4) return acct;
  return `${'•'.repeat(Math.max(0, acct.length - 4))}${acct.slice(-4)}`;
}
