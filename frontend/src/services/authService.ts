import type {
  AddressFields,
  AuthenticatedSession,
  Gender,
  LoginRequest,
  RecoveryQuestionAnswerInput,
  ResetPasswordRequest,
  SignatureType,
} from '@/types';
import { apiRequest } from './apiClient';

export interface RegistrationSessionResponse {
  registrationSessionToken: string;
  email: string | null;
  emailVerified: boolean;
  expiresAt: string;
}

export interface ForgotPasswordOptionsResponse {
  otpDailyLimitReached: boolean;
  fallbackAvailable: boolean;
  questions: Array<{ questionNumber: 1 | 2 | 3; questionText: string }>;
}

export interface RegisterCustomerPayload {
  registrationSessionToken: string;
  firstName: string;
  middleName: string;
  lastName: string;
  gender: Gender;
  dateOfBirth: string;
  mobileNumber?: string | null;
  email: string;
  currentAddress: AddressFields;
  sameAsCurrentAddress: boolean;
  permanentAddress: AddressFields | null;
  signatureType: SignatureType;
  signatureTypedText?: string | null;
  password: string;
  confirmPassword: string;
  recoveryAnswers: RecoveryQuestionAnswerInput[];
}

export interface RegisterCustomerResponse extends AuthenticatedSession {
  accountNumber: string;
  mockIfscCode: string;
}

export const authService = {
  async initRegistrationSession(registrationSessionToken?: string | null) {
    const { data } = await apiRequest<RegistrationSessionResponse>('/api/auth/session', {
      method: 'POST',
      body: registrationSessionToken ? { registrationSessionToken } : {},
      skipUnauthorizedRedirect: true,
    });
    return data;
  },

  async uploadRegistrationMedia(params: {
    registrationSessionToken: string;
    mediaKind: 'photo' | 'pdf' | 'signature';
    file?: File | Blob;
    filename?: string;
    signatureType?: SignatureType;
    typedText?: string;
    remove?: boolean;
  }) {
    if (params.file) {
      const form = new FormData();
      form.append('registrationSessionToken', params.registrationSessionToken);
      form.append('mediaKind', params.mediaKind);
      if (params.signatureType) form.append('signatureType', params.signatureType);
      if (params.typedText !== undefined) form.append('typedText', params.typedText);
      form.append('file', params.file, params.filename ?? 'upload.bin');
      const { data } = await apiRequest<Record<string, unknown>>('/api/auth/registration-media', {
        method: 'POST',
        formData: form,
        skipUnauthorizedRedirect: true,
      });
      return data;
    }

    const { data } = await apiRequest<Record<string, unknown>>('/api/auth/registration-media', {
      method: 'POST',
      body: {
        registrationSessionToken: params.registrationSessionToken,
        mediaKind: params.mediaKind,
        signatureType: params.signatureType,
        typedText: params.typedText,
        remove: Boolean(params.remove),
      },
      skipUnauthorizedRedirect: true,
    });
    return data;
  },

  async completeRegistration(payload: RegisterCustomerPayload) {
    const { data, message } = await apiRequest<RegisterCustomerResponse>('/api/auth/register', {
      method: 'POST',
      body: payload,
      skipUnauthorizedRedirect: true,
    });
    return { data, message };
  },

  async signIn(payload: LoginRequest) {
    const { data, message } = await apiRequest<AuthenticatedSession>('/api/auth/login', {
      method: 'POST',
      body: payload,
      skipUnauthorizedRedirect: true,
    });
    return { data, message };
  },

  async signOut() {
    await apiRequest<{ signedOut: boolean }>('/api/auth/logout', {
      method: 'POST',
      body: {},
      skipUnauthorizedRedirect: true,
    });
  },

  async getSession() {
    const { data } = await apiRequest<AuthenticatedSession>('/api/auth/me', {
      method: 'GET',
      skipUnauthorizedRedirect: true,
    });
    return data;
  },

  async getForgotPasswordOptions(email: string) {
    const { data } = await apiRequest<ForgotPasswordOptionsResponse>('/api/auth/forgot-password', {
      method: 'POST',
      body: { email },
      skipUnauthorizedRedirect: true,
    });
    return data;
  },

  async resetPassword(payload: ResetPasswordRequest) {
    const { data, message } = await apiRequest<{ message: string }>('/api/auth/reset-password', {
      method: 'POST',
      body: payload,
      skipUnauthorizedRedirect: true,
    });
    return { data, message };
  },
};
