/** Authentication, OTP verification, registration draft, and recovery types. */

import type { IsoTimestamp } from './common';
import type {
  AddressFields,
  Gender,
  RecoveryQuestionNumber,
  SignatureType,
} from './customer';

export type UserRole = 'customer' | 'admin' | 'operator';

export type OtpPurpose =
  | 'registration'
  | 'forgot_password'
  | 'account_reactivation'
  | 'card_reactivation';

export type OtpDeliveryState =
  | 'idle'
  | 'sending'
  | 'smtp_accepted'
  | 'verified'
  | 'invalid'
  | 'expired'
  | 'delivery_failed'
  | 'rate_limited';

export interface SendOtpRequest {
  email: string;
  purpose: OtpPurpose;
  registrationSessionToken?: string;
}

export interface SendOtpResponse {
  status: 'smtp_accepted';
  message: string;
  expiresInSeconds: number;
  resendCooldownSeconds: number;
  dailyLimitReached?: boolean;
}

export interface VerifyOtpRequest {
  email: string;
  otp: string;
  purpose: OtpPurpose;
  registrationSessionToken?: string;
}

export interface VerifyOtpResponse {
  verified: boolean;
  verifiedAt: IsoTimestamp;
  message: string;
  resetToken?: string;
  resetTokenExpiresInSeconds?: number;
}

export interface RecoveryQuestionAnswerInput {
  questionNumber: RecoveryQuestionNumber;
  answer: string;
}

export interface RegistrationFormState {
  registrationSessionToken: string | null;
  profilePhotoPreviewUrl: string | null;
  profilePhotoName: string | null;
  profilePhotoMime: string | null;
  pdfAttachmentName: string | null;
  pdfAttachmentSize: number | null;
  firstName: string;
  middleName: string;
  lastName: string;
  gender: Gender | '';
  dobDay: string;
  dobMonth: string;
  dobYear: string;
  mobileNumber: string;
  email: string;
  emailVerified: boolean;
  emailVerifiedAt: IsoTimestamp | null;
  otpCode: string;
  currentAddress: AddressFields;
  sameAsCurrentAddress: boolean;
  permanentAddress: AddressFields;
  signatureType: SignatureType;
  signatureTypedText: string;
  signatureImagePreviewUrl: string | null;
  signatureImageName: string | null;
  password: string;
  confirmPassword: string;
  passwordConfigured: boolean;
  recoveryAnswers: Record<RecoveryQuestionNumber, string>;
  recoveryQuestionsConfigured: boolean;
}

export interface LoginRequest {
  email: string;
  password: string;
}

export interface AuthenticatedSession {
  customerId: number;
  customerCode: string;
  email: string;
  role: UserRole;
  fullName: string;
  csrfToken: string;
  emailVerified: boolean;
  expiresAt: IsoTimestamp;
}

export interface ResetPasswordRequest {
  email: string;
  verificationMode: 'otp' | 'recovery_questions';
  otp?: string;
  resetToken?: string;
  recoveryAnswers?: RecoveryQuestionAnswerInput[];
  newPassword: string;
  confirmPassword: string;
}
