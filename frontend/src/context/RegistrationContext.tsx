import {
  createContext,
  useCallback,
  useContext,
  useState,
  type ReactNode,
} from 'react';
import type {
  AddressFields,
  RecoveryQuestionNumber,
  RegistrationFormState,
  SignatureType,
} from '@/types';
import { authService } from '@/services/authService';

const EMPTY_ADDRESS: AddressFields = {
  houseNumber: '',
  streetArea: '',
  city: '',
  district: '',
  state: '',
};

export function createInitialRegistrationForm(): RegistrationFormState {
  return {
    registrationSessionToken: null,
    profilePhotoPreviewUrl: null,
    profilePhotoName: null,
    profilePhotoMime: null,
    pdfAttachmentName: null,
    pdfAttachmentSize: null,
    firstName: '',
    middleName: '',
    lastName: '',
    gender: '',
    dobDay: '',
    dobMonth: '',
    dobYear: '',
    mobileNumber: '',
    email: '',
    emailVerified: false,
    emailVerifiedAt: null,
    otpCode: '',
    currentAddress: { ...EMPTY_ADDRESS },
    sameAsCurrentAddress: false,
    permanentAddress: { ...EMPTY_ADDRESS },
    signatureType: 'type',
    signatureTypedText: '',
    signatureImagePreviewUrl: null,
    signatureImageName: null,
    password: '',
    confirmPassword: '',
    passwordConfigured: false,
    recoveryAnswers: { 1: '', 2: '', 3: '' },
    recoveryQuestionsConfigured: false,
  };
}

interface RegistrationContextValue {
  form: RegistrationFormState;
  setForm: React.Dispatch<React.SetStateAction<RegistrationFormState>>;
  updateField: <K extends keyof RegistrationFormState>(
    key: K,
    value: RegistrationFormState[K]
  ) => void;
  updateCurrentAddressField: (field: keyof AddressFields, value: string) => void;
  updatePermanentAddressField: (field: keyof AddressFields, value: string) => void;
  setSameAsCurrentAddress: (checked: boolean) => void;
  updateRecoveryAnswer: (qNum: RecoveryQuestionNumber, answer: string) => void;
  setSignatureMode: (mode: SignatureType) => void;
  ensureSessionToken: () => Promise<string>;
  resetRegistration: () => void;
}

const RegistrationContext = createContext<RegistrationContextValue | null>(null);

export function RegistrationProvider({ children }: { children: ReactNode }) {
  const [form, setForm] = useState<RegistrationFormState>(createInitialRegistrationForm);

  const ensureSessionToken = useCallback(async (): Promise<string> => {
    if (form.registrationSessionToken) {
      return form.registrationSessionToken;
    }
    const sess = await authService.initRegistrationSession();
    setForm((prev) => ({
      ...prev,
      registrationSessionToken: sess.registrationSessionToken,
    }));
    return sess.registrationSessionToken;
  }, [form.registrationSessionToken]);

  const updateField = useCallback(
    <K extends keyof RegistrationFormState>(key: K, value: RegistrationFormState[K]) => {
      setForm((prev) => {
        const next: RegistrationFormState = { ...prev, [key]: value };
        // Changing email immediately invalidates previous OTP verification
        if (key === 'email') {
          const normalizedPrev = prev.email.trim().toLowerCase();
          const normalizedNext = String(value).trim().toLowerCase();
          if (normalizedPrev !== normalizedNext && prev.emailVerified) {
            next.emailVerified = false;
            next.emailVerifiedAt = null;
            next.otpCode = '';
          }
        }
        if (key === 'password' || key === 'confirmPassword') {
          next.passwordConfigured = Boolean(next.password && next.password === next.confirmPassword);
        }
        return next;
      });
    },
    []
  );

  const updateCurrentAddressField = useCallback((field: keyof AddressFields, value: string) => {
    setForm((prev) => {
      const nextCurrent = { ...prev.currentAddress, [field]: value };
      return {
        ...prev,
        currentAddress: nextCurrent,
        permanentAddress: prev.sameAsCurrentAddress ? { ...nextCurrent } : prev.permanentAddress,
      };
    });
  }, []);

  const updatePermanentAddressField = useCallback((field: keyof AddressFields, value: string) => {
    setForm((prev) => ({
      ...prev,
      sameAsCurrentAddress: false,
      permanentAddress: { ...prev.permanentAddress, [field]: value },
    }));
  }, []);

  const setSameAsCurrentAddress = useCallback((checked: boolean) => {
    setForm((prev) => ({
      ...prev,
      sameAsCurrentAddress: checked,
      permanentAddress: checked ? { ...prev.currentAddress } : prev.permanentAddress,
    }));
  }, []);

  const updateRecoveryAnswer = useCallback((qNum: RecoveryQuestionNumber, answer: string) => {
    setForm((prev) => {
      const nextAnswers = { ...prev.recoveryAnswers, [qNum]: answer };
      const allFilled = Boolean(
        nextAnswers[1].trim() && nextAnswers[2].trim() && nextAnswers[3].trim()
      );
      return {
        ...prev,
        recoveryAnswers: nextAnswers,
        recoveryQuestionsConfigured: allFilled,
      };
    });
  }, []);

  const setSignatureMode = useCallback((mode: SignatureType) => {
    setForm((prev) => ({
      ...prev,
      signatureType: mode,
      signatureImagePreviewUrl:
        mode === prev.signatureType ? prev.signatureImagePreviewUrl : null,
      signatureImageName:
        mode === prev.signatureType ? prev.signatureImageName : null,
    }));
  }, []);

  const resetRegistration = useCallback(() => {
    setForm(createInitialRegistrationForm());
  }, []);

  return (
    <RegistrationContext.Provider
      value={{
        form,
        setForm,
        updateField,
        updateCurrentAddressField,
        updatePermanentAddressField,
        setSameAsCurrentAddress,
        updateRecoveryAnswer,
        setSignatureMode,
        ensureSessionToken,
        resetRegistration,
      }}
    >
      {children}
    </RegistrationContext.Provider>
  );
}

export function useRegistration(): RegistrationContextValue {
  const ctx = useContext(RegistrationContext);
  if (!ctx) throw new Error('useRegistration must be used within RegistrationProvider.');
  return ctx;
}
