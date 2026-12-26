import axe from 'axe-core';
import { render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import {
  AccountNumberBoxes,
  AlertBanner,
  Button,
  CardPreview,
  Checkbox,
  CircleArrowButton,
  DataTable,
  DateDobInput,
  DenominationTable,
  FounderCredit,
  Input,
  KpiCard,
  MockstraLogo,
  Modal,
  ModuleIconBadge,
  NotificationBell,
  PagePillBadge,
  PasswordInput,
  PasswordStrengthBar,
  PhotoPdfUploader,
  PinBoxes,
  ProfileDropdown,
  RadioPillGroup,
  ReceiptModal,
  ReviewField,
  ReviewSection,
  SegmentedToggle,
  Sidebar,
  SignaturePad,
  StepNumberBadge,
  TopHeader,
} from '@/components';
import { createEmptyDenominationCounts } from '@/utils/currency';
import { GENDER_OPTIONS } from '@/types';
import { Landmark } from 'lucide-react';

async function checkA11y(label: string, container: HTMLElement) {
  const results = await axe.run(container, {
    rules: {
      // jsdom does not implement CSS color-contrast layout rendering
      'color-contrast': { enabled: false },
      region: { enabled: false },
    },
  });
  console.log(
    `AXE_REPORT ${label}: passes=${results.passes.length} violations=${results.violations.length} incomplete=${results.incomplete.length} inapplicable=${results.inapplicable.length}`
  );
  return results.violations;
}

describe('Accessibility checks (axe-core WCAG rules in jsdom)', () => {
  it('passes axe-core checks across brand, form, banking, and navigation components', async () => {
    const { container } = render(
      <div>
        <TopHeader
          onOpenMobileMenu={() => {}}
          notificationProps={{
            notifications: [],
            unreadCount: 0,
            onMarkRead: () => {},
            onMarkAllRead: () => {},
            onViewAll: () => {},
          }}
          profileProps={{
            fullName: 'Preview User',
            email: 'preview@mockstra.local',
            onProfile: () => {},
            onNotifications: () => {},
            onSignOut: () => {},
          }}
        />
        <main>
          <MockstraLogo variant="square-lg" />
          <FounderCredit />
          <CircleArrowButton onClick={() => {}} ariaLabel="Continue to experience" />
          <ModuleIconBadge module="dashboard" label="Dashboard" />
          <PagePillBadge asHeading={false} label="Create Account Form" />
          <StepNumberBadge step={1} />
          <SegmentedToggle
            ariaLabel="Account status"
            value="active"
            onChange={() => {}}
            options={[
              { value: 'active', label: 'Active' },
              { value: 'deactivated', label: 'Deactive' },
            ]}
          />
          <Button onClick={() => {}}>Submit</Button>
          <KpiCard label="Balance" value="₹0.00" icon={<Landmark size={18} />} />
          <CardPreview cardCategory="debit" cardholderName="HOLDER" />
          <Input label="Full Name" placeholder="Enter name" />
          <PasswordInput label="Password" placeholder="Enter password" />
          <PasswordStrengthBar password="MockstraBank1!" />
          <DateDobInput
            label="Date of Birth"
            day="15"
            month="08"
            year="1998"
            onChange={() => {}}
          />
          <Checkbox checked={false} onChange={() => {}} label="Same as current" />
          <RadioPillGroup
            name="gender"
            label="Gender"
            value="Male"
            onChange={() => {}}
            options={[...GENDER_OPTIONS]}
          />
          <AccountNumberBoxes value="4829163750280001" onChange={() => {}} />
          <PinBoxes length={4} value="1234" onChange={() => {}} masked label="ATM PIN" />
          <PinBoxes length={6} value="123456" onChange={() => {}} masked={false} label="OTP Code" />
          <AlertBanner tone="info" message="Simulation notice" />
          <PhotoPdfUploader
            profilePhotoPreviewUrl={null}
            profilePhotoName={null}
            pdfAttachmentName={null}
            pdfAttachmentSize={null}
            onImageSelected={() => {}}
            onImageRemoved={() => {}}
            onPdfSelected={() => {}}
            onPdfRemoved={() => {}}
          />
          <SignaturePad
            signatureType="type"
            typedText=""
            imagePreviewUrl={null}
            onTypeChange={() => {}}
            onTypedTextChange={() => {}}
            onImageSave={() => {}}
            onClear={() => {}}
          />
          <DenominationTable counts={createEmptyDenominationCounts()} onChange={() => {}} />
          <ReviewSection stepNumber={1} title="Review">
            <ReviewField label="Account" value="4829163750280001" />
          </ReviewSection>
          <DataTable
            caption="Transactions"
            columns={[{ key: 'id', header: 'ID', render: (r: { id: string }) => r.id }]}
            rows={[{ id: 'MTX1' }]}
            rowKey={(r) => r.id}
          />
          <Sidebar activeId="dashboard" onNavigate={() => {}} />
          <NotificationBell
            notifications={[]}
            unreadCount={0}
            onMarkRead={() => {}}
            onMarkAllRead={() => {}}
            onViewAll={() => {}}
          />
          <ProfileDropdown
            fullName="Preview User"
            email="preview@mockstra.local"
            onProfile={() => {}}
            onNotifications={() => {}}
            onSignOut={() => {}}
          />
        </main>
      </div>
    );

    const violations = await checkA11y('components_suite', container);
    expect(violations).toEqual([]);
  });

  it('passes axe-core checks for open Modal and ReceiptModal dialogs', async () => {
    const { container } = render(
      <>
        <Modal open onClose={() => {}} title="Confirmation">
          <p>Are you sure?</p>
        </Modal>
        <ReceiptModal
          open
          onClose={() => {}}
          transaction={{
            id: 1,
            transactionUid: 'MTX1',
            accountId: 1,
            customerId: 1,
            cardId: null,
            counterpartyAccountNumber: null,
            counterpartyIfsc: null,
            counterpartyName: null,
            transferPairId: null,
            reversalOfTransactionId: null,
            txType: 'deposit',
            direction: 'credit',
            amountPaise: 100000,
            balanceBeforePaise: 0,
            balanceAfterPaise: 100000,
            amountInWords: 'One Thousand Rupees Only',
            channel: 'branch_sim',
            entryMode: 'auto',
            valueDate: '2026-12-22',
            description: 'Cash deposit',
            status: 'completed',
            denominations: [],
            createdAt: '2026-12-22T15:00:00.000Z',
          }}
        />
      </>
    );

    const violations = await checkA11y('modals_suite', container);
    // Report only distinct structural violations cleanly
    expect(violations.map((v) => ({ id: v.id, impact: v.impact, nodes: v.nodes.length }))).toEqual([]);
  });
});
