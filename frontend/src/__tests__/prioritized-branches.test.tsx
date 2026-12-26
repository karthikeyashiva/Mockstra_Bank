import { useState } from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Search, ArrowRight, Lock } from 'lucide-react';
import { describe, expect, it, vi } from 'vitest';
import {
  AccountNumberBoxes,
  Button,
  CardPreview,
  ConfirmModal,
  DateDobInput,
  DenominationTable,
  Input,
  Modal,
  PagePillBadge,
  ReceiptModal,
  SegmentedToggle,
  Select,
  StepNumberBadge,
} from '@/components';
import { createEmptyDenominationCounts } from '@/utils/currency';

describe('Prioritized branch-coverage tests', () => {
  it('CardPreview covers compact, expiry formatting, inactive states, fallback name, and all categories', () => {
    const { rerender } = render(
      <CardPreview
        cardCategory="credit"
        cardholderName=""
        expiryMonth={8}
        expiryYear={2030}
        status="deactivated"
        compact
      />
    );
    expect(screen.getByText('Credit Card')).toBeInTheDocument();
    expect(screen.getByText('CARDHOLDER NAME')).toBeInTheDocument();
    expect(screen.getByText('08/30')).toBeInTheDocument();

    rerender(
      <CardPreview
        cardCategory="shopping"
        cardholderName="A. SHARMA"
        status="blocked_pin"
      />
    );
    expect(screen.getByText('Shopping Card')).toBeInTheDocument();
    expect(screen.getByText('MM/YY')).toBeInTheDocument();

    rerender(<CardPreview cardCategory="prepaid" cardholderName="B. NAIR" />);
    expect(screen.getByText('Prepaid Card')).toBeInTheDocument();
  });

  it('Button covers loading, non-pill, fullWidth, leftIcon/rightIcon, and size/variant branches', () => {
    const { rerender } = render(
      <Button
        variant="gradient"
        size="lg"
        pill={false}
        fullWidth
        leftIcon={<Search size={14} data-testid="btn-left-icon" />}
        rightIcon={<ArrowRight size={14} data-testid="btn-right-icon" />}
      >
        Continue
      </Button>
    );
    const btn = screen.getByRole('button', { name: /Continue/i });
    expect(btn.className).toContain('rounded-xl');
    expect(btn.className).toContain('w-full');
    expect(screen.getByTestId('btn-left-icon')).toBeInTheDocument();
    expect(screen.getByTestId('btn-right-icon')).toBeInTheDocument();

    rerender(
      <Button
        variant="ghost"
        size="sm"
        loading
        leftIcon={<Search size={14} data-testid="btn-left-icon" />}
        rightIcon={<ArrowRight size={14} data-testid="btn-right-icon" />}
      >
        Saving
      </Button>
    );
    expect(screen.getByRole('button', { name: /Saving/i })).toBeDisabled();
    expect(screen.queryByTestId('btn-left-icon')).not.toBeInTheDocument();
    expect(screen.queryByTestId('btn-right-icon')).not.toBeInTheDocument();
  });

  it('Input, Select, and DateDobInput cover required, icons, helperText, error, and disabled branches', async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    const onDob = vi.fn();

    const { rerender } = render(
      <>
        <Input
          label="Search Ref"
          required
          leftIcon={<Search size={14} data-testid="in-left" />}
          rightAdornment={<span data-testid="in-right">INR</span>}
          helperText="Enter reference ID"
        />
        <Select
          label="Card Category"
          required
          placeholder="Choose category"
          value=""
          onChange={onSelect}
          options={[
            { value: 'debit', label: 'Debit Card' },
            { value: 'credit', label: 'Credit Card', disabled: true },
          ]}
        />
        <DateDobInput
          label="DOB"
          day="01"
          month="02"
          year="2000"
          onChange={onDob}
          error="DOB is invalid"
        />
      </>
    );

    expect(screen.getByTestId('in-left')).toBeInTheDocument();
    expect(screen.getByTestId('in-right')).toBeInTheDocument();
    expect(screen.getByText('Enter reference ID')).toBeInTheDocument();
    expect(screen.getByText('DOB is invalid')).toHaveAttribute('role', 'alert');

    await user.selectOptions(screen.getByLabelText(/Card Category/i), 'debit');
    expect(onSelect).toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText('DOB month'), { target: { value: '1a2' } });
    expect(onDob).toHaveBeenCalledWith({ day: '01', month: '12', year: '2000' });
    fireEvent.change(screen.getByLabelText('DOB year'), { target: { value: '1999x' } });
    expect(onDob).toHaveBeenCalledWith({ day: '01', month: '02', year: '1999' });

    rerender(
      <>
        <Input label="Search Ref" disabled error="Account locked" />
        <Select
          label="Card Category"
          disabled
          error="Selection required"
          options={[{ value: 'debit', label: 'Debit Card' }]}
        />
      </>
    );
    expect(screen.getByLabelText('Search Ref')).toBeDisabled();
    expect(screen.getByText('Account locked')).toBeInTheDocument();
    expect(screen.getByText('Selection required')).toBeInTheDocument();
  });

  it('Modal and ConfirmModal cover closed state, subtitle, backdrop click, non-Escape key, and non-destructive mode', () => {
    const onClose = vi.fn();
    const { rerender } = render(
      <Modal open={false} onClose={onClose} title="Hidden Modal">
        <p>Hidden</p>
      </Modal>
    );
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

    rerender(
      <>
        <Modal open onClose={onClose} title="Visible Modal" subtitle="Sub details" size="lg">
          <p>Inner text</p>
        </Modal>
        <ConfirmModal
          open
          onClose={() => {}}
          onConfirm={() => {}}
          title="Approve"
          description="Confirm transfer"
          destructive={false}
          loading
          details={<span>Amount: ₹500.00</span>}
        />
      </>
    );

    expect(screen.getByText('Sub details')).toBeInTheDocument();
    expect(screen.getByText('Amount: ₹500.00')).toBeInTheDocument();

    // Non-Escape key does not close
    fireEvent.keyDown(window, { key: 'Enter' });
    expect(onClose).not.toHaveBeenCalled();

    // Inner content click does not close; backdrop click closes
    const dialogs = screen.getAllByRole('dialog');
    fireEvent.click(screen.getByText('Inner text'));
    expect(onClose).not.toHaveBeenCalled();
    fireEvent.click(dialogs[0]);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('ReceiptModal covers null transaction, counterparty details, reversed badge, no-download mode, and print', async () => {
    const user = userEvent.setup();
    const printSpy = vi.spyOn(window, 'print').mockImplementation(() => {});

    const { rerender } = render(<ReceiptModal open onClose={() => {}} transaction={null} />);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

    rerender(
      <ReceiptModal
        open
        onClose={() => {}}
        transaction={{
          id: 2,
          transactionUid: 'MTX200',
          accountId: 1,
          customerId: 1,
          cardId: null,
          counterpartyAccountNumber: '4829163750280002',
          counterpartyIfsc: 'MOCK0000002',
          counterpartyName: 'R. Verma',
          transferPairId: 'PAIR1',
          reversalOfTransactionId: null,
          txType: 'transfer_sent',
          direction: 'debit',
          amountPaise: 50000,
          balanceBeforePaise: 150000,
          balanceAfterPaise: 100000,
          amountInWords: 'Five Hundred Rupees Only',
          channel: 'online_transfer',
          entryMode: 'manual',
          valueDate: '2026-12-22',
          description: 'Transfer',
          status: 'reversed',
          denominations: [],
          createdAt: '2026-12-22T15:00:00.000Z',
        }}
      />
    );

    expect(screen.getByText('REVERSED')).toBeInTheDocument();
    expect(screen.getByText('R. Verma')).toBeInTheDocument();
    expect(screen.getByText('MOCK0000002')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Download PDF/i })).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Print/i }));
    expect(printSpy).toHaveBeenCalledTimes(1);
    printSpy.mockRestore();
  });

  it('AccountNumberBoxes covers readOnly/disabled guards, empty Backspace focus jump, error, and empty label', () => {
    const onChange = vi.fn();
    const { rerender } = render(
      <AccountNumberBoxes
        value="48"
        onChange={onChange}
        readOnly
        label=""
        error="Must be 16 digits"
      />
    );
    expect(screen.getByRole('alert')).toHaveTextContent('Must be 16 digits');
    const d1 = screen.getByLabelText('Account digit 1');
    fireEvent.paste(d1, { clipboardData: { getData: () => '4829163750280001' } });
    fireEvent.keyDown(d1, { key: 'ArrowRight' });
    expect(onChange).not.toHaveBeenCalled();

    rerender(<AccountNumberBoxes value="" onChange={onChange} />);
    const d2 = screen.getByLabelText('Account digit 2');
    fireEvent.paste(d2, { clipboardData: { getData: () => 'abcdef' } });
    expect(onChange).not.toHaveBeenCalled();
    fireEvent.keyDown(d2, { key: 'Backspace' });
    expect(document.activeElement).toBe(screen.getByLabelText('Account digit 1'));
  });

  it('DenominationTable covers readOnly, compact, includeOneRupee, hidden total/words, clear input, and error', async () => {
    const user = userEvent.setup();
    function Harness() {
      const [counts, setCounts] = useState({
        ...createEmptyDenominationCounts(),
        500: 1,
        1: 3,
      });
      return (
        <DenominationTable
          counts={counts}
          onChange={setCounts}
          includeOneRupee
          compact
          error="Please verify cash count"
        />
      );
    }

    const { rerender } = render(<Harness />);
    expect(screen.getByLabelText('Count for ₹1 notes')).toBeInTheDocument();
    expect(screen.getByTestId('denom-total')).toHaveTextContent('₹503.00');
    expect(screen.getByRole('alert')).toHaveTextContent('Please verify cash count');

    const n500 = screen.getByLabelText('Count for ₹500 notes');
    await user.clear(n500);
    expect(screen.getByTestId('denom-total')).toHaveTextContent('₹3.00');

    rerender(
      <DenominationTable
        counts={{ ...createEmptyDenominationCounts(), 2000: 2 }}
        onChange={() => {}}
        readOnly
        showTotalRow={false}
        showAmountInWords={false}
      />
    );
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
    expect(screen.queryByTestId('denom-total')).not.toBeInTheDocument();
    expect(screen.queryByTestId('denom-amount-words')).not.toBeInTheDocument();
  });

  it('PagePillBadge, StepNumberBadge, and SegmentedToggle render and toggle cleanly', async () => {
    const user = userEvent.setup();
    const onToggle = vi.fn();

    render(
      <>
        <PagePillBadge icon={<Lock size={14} data-testid="pill-icon" />} label="Sign In" />
        <PagePillBadge asHeading={false} label="Create Account Form" />
        <StepNumberBadge step={4} />
        <SegmentedToggle
          ariaLabel="Entry mode"
          size="md"
          value="auto"
          onChange={onToggle}
          options={[
            { value: 'auto', label: 'Auto' },
            { value: 'manual', label: 'Manual' },
          ]}
        />
      </>
    );

    expect(screen.getByRole('heading', { level: 1, name: 'Sign In' })).toBeInTheDocument();
    expect(screen.getByTestId('pill-icon')).toBeInTheDocument();
    expect(screen.getByText('Create Account Form')).toBeInTheDocument();
    expect(screen.getByText('4')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Auto' })).toHaveAttribute('aria-pressed', 'true');
    await user.click(screen.getByRole('button', { name: 'Manual' }));
    expect(onToggle).toHaveBeenCalledWith('manual');
  });
});
