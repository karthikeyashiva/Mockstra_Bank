import type {
  AccountStatus,
  AccountStatusChangeRequest,
  CreateSupportRequestPayload,
  CustomerDocumentMeta,
  CustomerProfile,
  RecoveryQuestionNumber,
  SupportRequestRecord,
  UpdateProfileRequest,
} from '@/types';
import { apiDownloadBlob, apiRequest } from './apiClient';

export interface CustomerRecoveryQuestionItem {
  questionNumber: RecoveryQuestionNumber;
  questionText: string;
  updatedAt?: string;
}

export interface CustomerRecoveryQuestionsResponse {
  configured: boolean;
  questions: CustomerRecoveryQuestionItem[];
}

export interface UpdateRecoveryQuestionsPayload {
  currentPassword: string;
  otp: string;
  recoveryAnswers: Array<{ questionNumber: RecoveryQuestionNumber; answer: string }>;
}

export const customerService = {
  async getProfile(): Promise<CustomerProfile> {
    const { data } = await apiRequest<CustomerProfile>('/api/customer/profile');
    return data;
  },

  async updateProfile(payload: UpdateProfileRequest): Promise<CustomerProfile> {
    const { data } = await apiRequest<CustomerProfile>('/api/customer/profile', {
      method: 'PUT',
      body: payload,
    });
    return data;
  },

  async listDocuments(): Promise<CustomerDocumentMeta[]> {
    const { data } = await apiRequest<CustomerDocumentMeta[]>('/api/customer/documents');
    return data;
  },

  async uploadDocument(
    docCategory: 'profile_photo' | 'pdf_attachment',
    file: File
  ): Promise<CustomerDocumentMeta> {
    const form = new FormData();
    form.append('docCategory', docCategory);
    form.append('file', file, file.name);
    const { data } = await apiRequest<CustomerDocumentMeta>('/api/customer/documents', {
      method: 'POST',
      formData: form,
    });
    return data;
  },

  async removeDocument(docCategory: 'profile_photo' | 'pdf_attachment') {
    const { data } = await apiRequest<{ removed: boolean; docCategory: string }>(
      `/api/customer/documents/${docCategory}`,
      { method: 'DELETE' }
    );
    return data;
  },

  async downloadDocument(documentId: number, fallbackFilename: string) {
    await apiDownloadBlob(`/api/customer/documents/${documentId}?download=1`, fallbackFilename);
  },

  async changeAccountStatus(payload: AccountStatusChangeRequest) {
    const { data, message } = await apiRequest<{
      status: AccountStatus;
      accountNumber: string;
      deactivatedAt: string | null;
    }>('/api/customer/account-status', {
      method: 'POST',
      body: payload,
    });
    return { data, message };
  },

  async getReactivationOptions(): Promise<{
    otpDailyLimitReached: boolean;
    fallbackAvailable: boolean;
  }> {
    const { data } = await apiRequest<{
      otpDailyLimitReached: boolean;
      fallbackAvailable: boolean;
    }>('/api/customer/reactivation-options');
    return data;
  },

  async getRecoveryQuestions(): Promise<CustomerRecoveryQuestionsResponse> {
    const { data } = await apiRequest<CustomerRecoveryQuestionsResponse>(
      '/api/customer/recovery-questions'
    );
    return data;
  },

  async updateRecoveryQuestions(
    payload: UpdateRecoveryQuestionsPayload
  ): Promise<{ data: CustomerRecoveryQuestionsResponse; message?: string }> {
    const { data, message } = await apiRequest<CustomerRecoveryQuestionsResponse>(
      '/api/customer/recovery-questions',
      {
        method: 'POST',
        body: payload,
      }
    );
    return { data, message };
  },

  async listSupportRequests(): Promise<SupportRequestRecord[]> {
    const { data } = await apiRequest<{ items: SupportRequestRecord[] }>(
      '/api/customer/support-requests'
    );
    return data.items;
  },

  async createSupportRequest(payload: CreateSupportRequestPayload): Promise<SupportRequestRecord> {
    const { data } = await apiRequest<SupportRequestRecord>('/api/customer/support-requests', {
      method: 'POST',
      body: payload,
    });
    return data;
  },

  async closeSupportRequest(requestUid: string, note?: string): Promise<SupportRequestRecord> {
    const { data } = await apiRequest<SupportRequestRecord>(
      `/api/customer/support-requests/${encodeURIComponent(requestUid)}/close`,
      {
        method: 'PATCH',
        body: note ? { note } : {},
      }
    );
    return data;
  },
};
