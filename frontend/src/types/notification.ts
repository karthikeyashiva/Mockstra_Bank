/** Persistent banking notification types. */

import type { IsoTimestamp } from './common';

export type NotificationEventType =
  | 'deposit_completed'
  | 'withdrawal_completed'
  | 'atm_withdrawal_completed'
  | 'atm_deposit_completed'
  | 'transfer_sent'
  | 'transfer_received'
  | 'card_created'
  | 'card_deactivated'
  | 'card_reactivated'
  | 'card_pin_reset'
  | 'account_status_changed'
  | 'security_warning'
  | 'password_updated';

export interface BankingNotification {
  id: number;
  eventType: NotificationEventType;
  title: string;
  message: string;
  relatedEntityType: string | null;
  relatedEntityId: string | null;
  isRead: boolean;
  readAt: IsoTimestamp | null;
  createdAt: IsoTimestamp;
}

export interface NotificationListResponse {
  items: BankingNotification[];
  unreadCount: number;
}
