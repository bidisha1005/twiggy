import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import { OrderTracker } from './OrderTracker';
import { api } from '../lib/api';
import type { OrderStatusPayload } from '../lib/types';

vi.mock('../lib/api', () => ({
  api: {
    trackOrder: vi.fn(),
    cancelOrder: vi.fn(),
  },
}));

const placedOrder: OrderStatusPayload = {
  order_id: 'order-12345678',
  status: 'PLACED',
  total: 686,
  restaurant_name: 'Chaat Hub 1',
  placed_at: new Date().toISOString(),
  cancellable: true,
};

describe('OrderTracker', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.clearAllMocks();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('polls every 5s and disables cancellation once PREPARING', async () => {
    vi.mocked(api.trackOrder).mockResolvedValueOnce({
      ...placedOrder,
      status: 'PREPARING',
      cancellable: false,
    });

    render(<OrderTracker initialOrder={placedOrder} pollIntervalMs={5000} />);

    expect(screen.getByTestId('order-status-badge')).toHaveTextContent('PLACED');
    expect(screen.getByTestId('cancel-order-btn')).toBeEnabled();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });

    expect(api.trackOrder).toHaveBeenCalledWith('order-12345678');
    expect(screen.getByTestId('order-status-badge')).toHaveTextContent('PREPARING');
    expect(screen.getByTestId('cancel-order-btn')).toBeDisabled();
  });
});
