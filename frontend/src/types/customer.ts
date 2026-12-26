/** Customer profile, address, document BLOB metadata, signature, and recovery types. */

import type { IsoDate, IsoTimestamp } from './common';

export type Gender =
  | 'Male'
  | 'Female'
  | 'Prefer not to say'
  | 'Not specified'
  | 'Prefer not to say / Not specified';
export const GENDER_OPTIONS: ReadonlyArray<{ value: Gender; label: string }> = [
  { value: 'Male', label: 'Male' },
  { value: 'Female', label: 'Female' },
  { value: 'Prefer not to say', label: 'Prefer not to say' },
  { value: 'Not specified', label: 'Not specified' },
];
export type AddressType = 'current' | 'permanent';
export type SignatureType = 'type' | 'draw' | 'upload';
export type DocumentCategory =
  | 'profile_photo'
  | 'pdf_attachment'
  | 'signature_upload'
  | 'kyc_document';
export type RecoveryQuestionNumber = 1 | 2 | 3;

export const RECOVERY_QUESTIONS: Readonly<Record<RecoveryQuestionNumber, string>> = {
  1: 'What is your school name?',
  2: 'What is your favourite hero or heroine name?',
  3: 'Who is your best friend?',
};

export interface AddressFields {
  houseNumber: string;
  streetArea: string;
  city: string;
  district: string;
  state: string;
}

export interface CustomerAddress extends AddressFields {
  id: number;
  addressType: AddressType;
  sameAsCurrent: boolean;
  updatedAt: IsoTimestamp;
}

export interface CustomerDocumentMeta {
  id: number;
  docCategory: DocumentCategory;
  originalFilename: string;
  mimeType: string;
  byteSize: number;
  sha256Hex: string;
  isActive: boolean;
  downloadUrl: string;
  uploadedAt: IsoTimestamp;
}

export interface CustomerSignature {
  signatureType: SignatureType;
  typedText: string | null;
  fontFamily: string | null;
  imageUrl: string | null;
  imageMimeType: string | null;
  updatedAt: IsoTimestamp;
}

export interface CustomerProfile {
  customerId: number;
  customerCode: string;
  email: string;
  emailVerified: boolean;
  emailVerifiedAt: IsoTimestamp | null;
  firstName: string;
  middleName: string;
  lastName: string;
  fullName: string;
  gender: Gender;
  dateOfBirth: IsoDate;
  age: number;
  mobileNumber: string | null;
  currentAddress: CustomerAddress;
  permanentAddress: CustomerAddress;
  profilePhotoUrl: string | null;
  pdfAttachment: CustomerDocumentMeta | null;
  signature: CustomerSignature | null;
  recoveryQuestionsConfigured: boolean;
  createdAt: IsoTimestamp;
}

export interface UpdateProfileRequest {
  firstName?: string;
  middleName?: string;
  lastName?: string;
  mobileNumber?: string | null;
  currentAddress?: AddressFields;
  sameAsCurrentAddress?: boolean;
  permanentAddress?: AddressFields | null;
}

export type SupportCategory = 'account' | 'card' | 'transaction' | 'otp_security' | 'general';
export type SupportStatus = 'open' | 'in_review' | 'resolved' | 'closed';

export interface SupportRequestRecord {
  id: number;
  requestUid: string;
  customerId: number;
  category: SupportCategory;
  subject: string;
  description: string;
  status: SupportStatus;
  resolutionNote: string | null;
  createdAt: IsoTimestamp;
  updatedAt: IsoTimestamp;
}

export interface CreateSupportRequestPayload {
  category: SupportCategory;
  subject: string;
  description: string;
}
