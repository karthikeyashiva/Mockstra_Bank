import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { GENDER_OPTIONS } from '@/types';
import {
  ConfirmModal,
  DataTable,
  DateDobInput,
  Modal,
  PasswordInput,
  PasswordStrengthBar,
  PinBoxes,
  ProfileDropdown,
  RadioPillGroup,
  ReceiptModal,
  ToastContainer,
  TopHeader,
} from '@/components';

describe('Additional reusable components coverage', () => {
  it('PasswordInput places single toggle button strictly OUTSIDE the bordered input container', async () => {
    const user = userEvent.setup();
    const { container } = render(
      <PasswordInput label="Password" placeholder="Enter password" defaultValue="SecretPass123!" />
    );
    const input = screen.getByLabelText('Password') as HTMLInputElement;
    const buttons = screen.getAllByRole('button', { name: /secret visibility/i });
    expect(buttons).toHaveLength(1);
    const toggleBtn = buttons[0];
    // Toggle button must NOT be inside the input's bordered parent element
    expect(input.parentElement?.contains(toggleBtn)).toBe(false);
    expect(container.querySelectorAll('button').length).toBe(1);

    expect(input).toHaveAttribute('type', 'password');
    await user.click(toggleBtn);
    expect(input).toHaveAttribute('type', 'text');
    expect(input.value).toBe('SecretPass123!');
  });

  it('PinBoxes renders exactly 1 external eye button for masked PIN and 0 eye buttons for OTP', async () => {
    const user = userEvent.setup();
    const onPin = vi.fn();
    const { rerender, container } = render(
      <PinBoxes
        length={4}
        value="1234"
        onChange={onPin}
        masked
        label="ATM PIN"
        ariaPrefix="ATM PIN digit"
      />
    );
    const pinButtons = screen.getAllByRole('button', { name: /Show PIN|Hide PIN/i });
    expect(pinButtons).toHaveLength(1);
    expect(pinButtons[0]).toHaveAttribute('aria-pressed', 'false');
    expect(screen.getByLabelText('ATM PIN digit 1')).toHaveAttribute('type', 'password');
    await user.click(pinButtons[0]);
    expect(screen.getByLabelText('ATM PIN digit 1')).toHaveAttribute('type', 'text');
    expect(screen.getByRole('button', { name: 'Hide PIN' })).toHaveAttribute('aria-pressed', 'true');

    rerender(<PinBoxes length={6} value="123456" onChange={onPin} masked={false} label="6-Digit OTP" />);
    expect(container.querySelectorAll('button')).toHaveLength(0);
  });

  it('PasswordStrengthBar displays live strength and criteria', () => {
    const { rerender } = render(<PasswordStrengthBar password="" />);
    expect(screen.getByText(/Minimum 12 characters/i)).toBeInTheDocument();
    rerender(<PasswordStrengthBar password="MockstraBank1!" />);
    expect(screen.getByText(/Strong password/i)).toBeInTheDocument();
    rerender(<PasswordStrengthBar password="abc" />);
    expect(screen.getByText(/Weak password/i)).toBeInTheDocument();
  });

  it('DateDobInput sanitizes digits and reports changes', () => {
    const onChange = vi.fn();
    render(<DateDobInput label="DOB" day="12" month="05" year="1995" onChange={onChange} />);
    fireEvent.change(screen.getByLabelText('DOB day'), { target: { value: '2a3' } });
    expect(onChange).toHaveBeenCalledWith({ day: '23', month: '05', year: '1995' });
  });

  it('RadioPillGroup updates selection and aria-checked', async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(
      <RadioPillGroup
        name="gender"
        label="Gender"
        value="Male"
        onChange={onChange}
        options={[...GENDER_OPTIONS]}
      />
    );
    expect(screen.getByRole('radio', { name: 'Male' })).toHaveAttribute('aria-checked', 'true');
    await user.click(screen.getByRole('radio', { name: 'Female' }));
    expect(onChange).toHaveBeenCalledWith('Female');
    await user.click(screen.getByRole('radio', { name: 'Prefer not to say' }));
    expect(onChange).toHaveBeenCalledWith('Prefer not to say');
    await user.click(screen.getByRole('radio', { name: 'Not specified' }));
    expect(onChange).toHaveBeenCalledWith('Not specified');
  });

  it('Modal closes on Escape key and ConfirmModal fires onConfirm', async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    const onConfirm = vi.fn();
    render(
      <>
        <Modal open onClose={onClose} title="Info">
          <p>Body</p>
        </Modal>
        <ConfirmModal
          open
          onClose={() => {}}
          onConfirm={onConfirm}
          title="Deactivate"
          description="Confirm deactivation"
          confirmLabel="Deactivate Now"
          destructive
        />
      </>
    );
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(onClose).toHaveBeenCalled();
    await user.click(screen.getByRole('button', { name: 'Deactivate Now' }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  it('DataTable supports sorting, loading skeleton, and empty state', async () => {
    const user = userEvent.setup();
    const rows = [
      { id: '2', amount: 500 },
      { id: '1', amount: 100 },
    ];
    const { rerender } = render(
      <DataTable
        columns={[
          { key: 'id', header: 'ID', sortable: true, sortValue: (r) => r.id, render: (r) => r.id },
          { key: 'amount', header: 'Amount', render: (r) => r.amount },
        ]}
        rows={rows}
        rowKey={(r) => r.id}
      />
    );
    await user.click(screen.getByRole('button', { name: 'ID' }));
    const cells = screen.getAllByRole('cell');
    expect(cells[0]).toHaveTextContent('1');

    rerender(
      <DataTable
        loading
        columns={[{ key: 'id', header: 'ID', render: (r: { id: string }) => r.id }]}
        rows={[]}
        rowKey={(r) => r.id}
      />
    );
    expect(document.querySelector('[aria-busy="true"]')).toBeInTheDocument();

    rerender(
      <DataTable
        columns={[{ key: 'id', header: 'ID', render: (r: { id: string }) => r.id }]}
        rows={[]}
        rowKey={(r) => r.id}
        emptyTitle="Empty"
      />
    );
    expect(screen.getByText('Empty')).toBeInTheDocument();
  });

  it('ProfileDropdown and TopHeader actions fire callbacks', async () => {
    const user = userEvent.setup();
    const onSignOut = vi.fn();
    const onOpenMobileMenu = vi.fn();
    render(
      <TopHeader
        onOpenMobileMenu={onOpenMobileMenu}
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
          onSignOut,
        }}
      />
    );
    await user.click(screen.getByRole('button', { name: 'Open navigation menu' }));
    expect(onOpenMobileMenu).toHaveBeenCalledTimes(1);
    await user.click(screen.getByRole('button', { name: 'Profile' }));
    await user.click(screen.getByRole('menuitem', { name: 'Sign Out' }));
    expect(onSignOut).toHaveBeenCalledTimes(1);
  });

  it('ReceiptModal renders committed transaction without PIN and ToastContainer dismisses', async () => {
    const user = userEvent.setup();
    const onDismiss = vi.fn();
    render(
      <>
        <ReceiptModal
          open
          onClose={() => {}}
          onDownloadPdf={() => {}}
          accountNumberMasked="••••••••••••0001"
          transaction={{
            id: 1,
            transactionUid: 'MTX100',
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
            amountPaise: 330000,
            balanceBeforePaise: 0,
            balanceAfterPaise: 330000,
            amountInWords: 'Three Thousand Three Hundred Rupees Only',
            channel: 'branch_sim',
            entryMode: 'auto',
            valueDate: '2026-12-22',
            description: 'Cash deposit',
            status: 'completed',
            denominations: [],
            createdAt: '2026-12-22T15:00:00.000Z',
          }}
        />
        <ToastContainer
          toasts={[{ id: 't1', tone: 'success', message: 'Saved cleanly' }]}
          onDismiss={onDismiss}
        />
      </>
    );
    expect(screen.getByText('MTX100')).toBeInTheDocument();
    expect(screen.getAllByText('₹3,300.00')).toHaveLength(2);
    await user.click(screen.getByRole('button', { name: 'Dismiss message' }));
    expect(onDismiss).toHaveBeenCalledWith('t1');
  });

  it('ProfileDropdown shows My Profile item without secret fields', async () => {
    const user = userEvent.setup();
    const onProfile = vi.fn();
    render(
      <ProfileDropdown
        fullName="Preview User"
        email="preview@mockstra.local"
        onProfile={onProfile}
        onNotifications={() => {}}
        onSecurity={() => {}}
        onSignOut={() => {}}
      />
    );
    await user.click(screen.getByRole('button', { name: 'Open profile menu' }));
    await user.click(screen.getByRole('menuitem', { name: 'My Profile' }));
    expect(onProfile).toHaveBeenCalledTimes(1);
  });

  it('ProfileDropdown with photoUrl opens dropdown menu on avatar click (mobile accessible) and shows View Profile Photo', async () => {
    const user = userEvent.setup();
    const onPhotoClick = vi.fn();
    render(
      <ProfileDropdown
        fullName="Preview User"
        email="preview@mockstra.local"
        gender="Female"
        photoUrl="/api/profile-photo/1"
        onProfile={() => {}}
        onNotifications={() => {}}
        onSecurity={() => {}}
        onPhotoClick={onPhotoClick}
        onSignOut={() => {}}
      />
    );
    await user.click(screen.getByRole('button', { name: 'Open profile menu' }));
    expect(screen.getByRole('menu')).toBeInTheDocument();
    const viewPhotoItem = screen.getByRole('menuitem', { name: /View Profile Photo/i });
    expect(viewPhotoItem).toBeInTheDocument();
    await user.click(viewPhotoItem);
    expect(onPhotoClick).toHaveBeenCalledTimes(1);
  });
});
