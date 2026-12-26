import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Preview } from './Preview';
import type { OrderPreview } from '../lib/types';

const basePreview: OrderPreview = {
  confirmation_id: 'tok-abc-123',
  expires_at: new Date(Date.now() + 300_000).toISOString(),
  stage: 1,
  requires_second_confirmation: false,
  total: 686,
  eta_minutes: 18,
  restaurant_name: 'Chaat Hub 1',
  address: 'Bengaluru (Estimated city centre)',
  location_is_estimated: true,
  items: [
    { dish_id: 'D0001', dish_name: 'Mysore Masala Dosa', quantity: 2, unit_price: 343, line_total: 686 },
  ],
};

describe('Preview', () => {
  it('renders snapshot and triggers Approve and Cancel', async () => {
    const user = userEvent.setup();
    const onApprove = vi.fn();
    const onCancel = vi.fn();
    render(<Preview preview={basePreview} onApprove={onApprove} onCancel={onCancel} />);

    expect(screen.getByText(/Mysore Masala Dosa/)).toBeInTheDocument();
    expect(screen.getByText('Estimated')).toBeInTheDocument();
    expect(screen.getAllByText('₹686').length).toBeGreaterThanOrEqual(2);

    await user.click(screen.getByTestId('approve-preview-1'));
    expect(onApprove).toHaveBeenCalledWith('tok-abc-123');

    await user.click(screen.getByTestId('cancel-preview-btn'));
    expect(onCancel).toHaveBeenCalledWith('tok-abc-123');
  });

  it('shows distinct Stage-2 warning banner above ₹2,000', () => {
    render(
      <Preview
        preview={{
          ...basePreview,
          stage: 2,
          total: 2058,
          requires_second_confirmation: true,
          items: [
            { dish_id: 'D0001', dish_name: 'Mysore Masala Dosa', quantity: 6, unit_price: 343, line_total: 2058 },
          ],
        }}
        onApprove={vi.fn()}
        onCancel={vi.fn()}
      />,
    );

    expect(screen.getByTestId('high-value-warning')).toHaveTextContent(/Stage 2 of 2/i);
    expect(screen.getByTestId('approve-preview-2')).toHaveTextContent(/Final approve · ₹2,058/i);
  });

  it('disables buttons when stale', () => {
    render(<Preview preview={basePreview} isStale onApprove={vi.fn()} onCancel={vi.fn()} />);

    expect(screen.getByText('Superseded')).toBeInTheDocument();
    expect(screen.getByTestId('approve-preview-1')).toBeDisabled();
    expect(screen.getByTestId('cancel-preview-btn')).toBeDisabled();
  });
});
