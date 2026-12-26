import {
  GENDER_OPTIONS,
  RECOVERY_QUESTIONS,
  type Gender,
  type RecoveryQuestionNumber,
  type RegistrationFormState,
} from '@/types';
import { authService, type RegisterCustomerPayload, type RegisterCustomerResponse } from '@/services/authService';
import {
  addressSchema,
  emailSchema,
  strongPasswordSchema,
  validateDobFields,
} from '@/utils/validation';
import { dmyToIso } from '@/utils/dates';

const ALLOWED_GENDER_VALUES = new Set<string>(GENDER_OPTIONS.map((g) => g.value));

export function dataUrlToBlob(dataUrl: string): Blob {
  const parts = dataUrl.split(',');
  if (parts.length !== 2) {
    throw new Error('Invalid image data URL.');
  }
  const header = parts[0];
  const base64 = parts[1];
  const mimeMatch = /data:([^;]+);base64/i.exec(header);
  const mime = mimeMatch ? mimeMatch[1] : 'image/png';
  const binary = window.atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  return new Blob([bytes], { type: mime });
}

export interface ValidatedRegistrationResult {
  ok: true;
  payload: RegisterCustomerPayload;
}

export interface ValidationFailureResult {
  ok: false;
  error: string;
}

export function validateRegistrationForCompletion(
  form: RegistrationFormState,
  sessionToken: string
): ValidatedRegistrationResult | ValidationFailureResult {
  const firstName = form.firstName.trim();
  const middleName = form.middleName.trim();
  const lastName = form.lastName.trim();

  if (!firstName || !lastName) {
    return { ok: false, error: 'First Name and Last Name are required.' };
  }

  if (!ALLOWED_GENDER_VALUES.has(form.gender)) {
    return {
      ok: false,
      error: 'Please select Gender (Male, Female, Prefer not to say, or Not specified).',
    };
  }

  const dobError = validateDobFields(form.dobDay, form.dobMonth, form.dobYear);
  const dobIso = dmyToIso(form.dobDay, form.dobMonth, form.dobYear);
  if (dobError || !dobIso) {
    return { ok: false, error: dobError ?? 'Enter a valid Date of Birth (DD / MM / YYYY).' };
  }

  const mobileClean = form.mobileNumber.trim();
  if (mobileClean && !/^[+\d\s()-]{7,20}$/.test(mobileClean)) {
    return { ok: false, error: 'Mobile number must be 7–20 digits or phone characters.' };
  }

  const parsedEmail = emailSchema.safeParse(form.email);
  if (!parsedEmail.success) {
    return {
      ok: false,
      error: parsedEmail.error.issues[0]?.message ?? 'Enter a valid email address.',
    };
  }

  if (!form.emailVerified) {
    return {
      ok: false,
      error: 'Please verify your email address with the 6-digit Brevo OTP before continuing.',
    };
  }

  const curAddr = addressSchema.safeParse(form.currentAddress);
  if (!curAddr.success) {
    return {
      ok: false,
      error: `Current Address: ${curAddr.error.issues[0]?.message ?? 'All fields are required.'}`,
    };
  }

  let permanentPayload = null;
  if (!form.sameAsCurrentAddress) {
    const permAddr = addressSchema.safeParse(form.permanentAddress);
    if (!permAddr.success) {
      return {
        ok: false,
        error: `Permanent Address: ${permAddr.error.issues[0]?.message ?? 'All fields are required.'}`,
      };
    }
    permanentPayload = permAddr.data;
  }

  if (form.signatureType === 'type') {
    if (!form.signatureTypedText.trim()) {
      return { ok: false, error: 'Please type your signature or choose Draw / Upload Image.' };
    }
  } else if (!form.signatureImagePreviewUrl) {
    return {
      ok: false,
      error:
        form.signatureType === 'draw'
          ? 'Please draw and click Save Signature before completing registration.'
          : 'Please upload a signature image (JPG, JPEG, PNG, or WebP).',
    };
  }

  const pwCheck = strongPasswordSchema.safeParse(form.password);
  if (!pwCheck.success) {
    return {
      ok: false,
      error: pwCheck.error.issues[0]?.message ?? 'Password does not meet security requirements.',
    };
  }
  if (form.password !== form.confirmPassword) {
    return { ok: false, error: 'Create Password and Confirm Password do not match.' };
  }

  for (const qNum of [1, 2, 3] as RecoveryQuestionNumber[]) {
    if (!form.recoveryAnswers[qNum].trim()) {
      return {
        ok: false,
        error: `Please answer Recovery Question Q${qNum}: ${RECOVERY_QUESTIONS[qNum]}`,
      };
    }
  }

  return {
    ok: true,
    payload: {
      registrationSessionToken: sessionToken,
      firstName,
      middleName,
      lastName,
      gender: form.gender as Gender,
      dateOfBirth: dobIso,
      mobileNumber: mobileClean || null,
      email: parsedEmail.data,
      currentAddress: curAddr.data,
      sameAsCurrentAddress: form.sameAsCurrentAddress,
      permanentAddress: form.sameAsCurrentAddress ? curAddr.data : permanentPayload,
      signatureType: form.signatureType,
      signatureTypedText: form.signatureType === 'type' ? form.signatureTypedText.trim() : null,
      password: form.password,
      confirmPassword: form.confirmPassword,
      recoveryAnswers: [
        { questionNumber: 1, answer: form.recoveryAnswers[1].trim() },
        { questionNumber: 2, answer: form.recoveryAnswers[2].trim() },
        { questionNumber: 3, answer: form.recoveryAnswers[3].trim() },
      ],
    },
  };
}

export async function syncAndSubmitRegistration(
  form: RegistrationFormState,
  ensureSessionToken: () => Promise<string>
): Promise<{ data: RegisterCustomerResponse; message: string }> {
  const token = await ensureSessionToken();
  const check = validateRegistrationForCompletion(form, token);
  if (!check.ok) {
    throw new Error(check.error);
  }

  // Ensure typed signature metadata or drawn data URL is persisted cleanly on the registration session.
  if (form.signatureType === 'type') {
    await authService.uploadRegistrationMedia({
      registrationSessionToken: token,
      mediaKind: 'signature',
      signatureType: 'type',
      typedText: form.signatureTypedText.trim(),
    });
  } else if (
    form.signatureType === 'draw' &&
    form.signatureImagePreviewUrl &&
    form.signatureImagePreviewUrl.startsWith('data:')
  ) {
    const sigBlob = dataUrlToBlob(form.signatureImagePreviewUrl);
    await authService.uploadRegistrationMedia({
      registrationSessionToken: token,
      mediaKind: 'signature',
      signatureType: 'draw',
      file: sigBlob,
      filename: form.signatureImageName || 'drawn-signature.png',
    });
  }

  const res = await authService.completeRegistration(check.payload);
  return {
    data: res.data,
    message: res.message ?? 'Account created successfully.',
  };
}
