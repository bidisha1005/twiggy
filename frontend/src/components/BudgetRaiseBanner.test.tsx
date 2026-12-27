import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { BudgetRaiseBanner } from './BudgetRaiseBanner';

describe('BudgetRaiseBanner', () => {
  it('offers one-click raise to exact needed total, rounded up, or custom amount', async () => {
    const user = userEvent.setup();
    const onRaise = vi.fn().mockResolvedValue(undefined);
    const onDismiss = vi.fn();

    render(
      <BudgetRaiseBanner
        offer={{ needed: 544, cap: 500, retryLabel: 'add' }}
        pending={false}
        onRaise={onRaise}
        onDismiss={onDismiss}
      />,
    );

    expect(screen.getByText(/This needs ₹544/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Raise to ₹544 & add/ }));
    expect(onRaise).toHaveBeenCalledWith(544);

    await user.click(screen.getByRole('button', { name: 'Raise to ₹600' }));
    expect(onRaise).toHaveBeenCalledWith(600);

    const input = screen.getByLabelText('Custom budget amount in rupees');
    await user.clear(input);
    await user.type(input, '750');
    await user.click(screen.getByRole('button', { name: 'Set' }));
    expect(onRaise).toHaveBeenCalledWith(750);

    await user.click(screen.getByRole('button', { name: 'Keep ₹500' }));
    expect(onDismiss).toHaveBeenCalledTimes(1);
  });

  it('rejects custom budget below needed total', async () => {
    const user = userEvent.setup();
    const onRaise = vi.fn().mockResolvedValue(undefined);

    render(
      <BudgetRaiseBanner
        offer={{ needed: 544, cap: 500 }}
        pending={false}
        onRaise={onRaise}
        onDismiss={vi.fn()}
      />,
    );

    const input = screen.getByLabelText('Custom budget amount in rupees');
    await user.clear(input);
    await user.type(input, '520');
    await user.click(screen.getByRole('button', { name: 'Set' }));
    expect(onRaise).not.toHaveBeenCalled();
    expect(screen.getByRole('alert')).toHaveTextContent('Needs at least ₹544');
  });
});
