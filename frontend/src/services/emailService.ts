import type {
  SendOtpRequest,
  SendOtpResponse,
  VerifyOtpRequest,
  VerifyOtpResponse,
} from '@/types';
import { apiRequest } from './apiClient';

export const emailService = {
  async sendOtp(payload: SendOtpRequest): Promise<SendOtpResponse> {
    const { data } = await apiRequest<SendOtpResponse>('/api/email/send-otp', {
      method: 'POST',
      body: payload,
      skipUnauthorizedRedirect: true,
    });
    return data;
  },

  async verifyOtp(payload: VerifyOtpRequest): Promise<VerifyOtpResponse> {
    const { data } = await apiRequest<VerifyOtpResponse>('/api/email/verify-otp', {
      method: 'POST',
      body: payload,
      skipUnauthorizedRedirect: true,
    });
    return data;
  },
};
