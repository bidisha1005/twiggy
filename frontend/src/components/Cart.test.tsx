import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Cart } from './Cart';
import type { CartState } from '../lib/types';

const sampleCart: CartState = {
  restaurant_id: 'R001',
  restaurant_name: 'Chaat Hub 1',
  restaurant_is_open: true,
  items: [
    {
      dish_id: 'D0001',
      dish_name: 'Mysore Masala Dosa',
      unit_price: 343,
      quantity: 1,
      line_total: 343,
      eligible: true,
    },
  ],
  version: 2,
  total: 343,
  budget: 800,
  effective_cap: 800,
  remaining_budget: 457,
  eta_minutes: 18,
};

describe('Cart', () => {
  it('invokes quantity, remove, clear, and review callbacks', async () => {
    const user = userEvent.setup();
    const onUpdateQuantity = vi.fn();
    const onRemove = vi.fn();
    const onClear = vi.fn();
    const onReviewOrder = vi.fn();

    render(
      <Cart
        cart={sampleCart}
        onUpdateQuantity={onUpdateQuantity}
        onRemove={onRemove}
        onClear={onClear}
        onReviewOrder={onReviewOrder}
      />,
    );

    expect(screen.getByTestId('cart-total')).toHaveTextContent('₹343');
    expect(screen.getByText('₹457')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Increase quantity of Mysore Masala Dosa/i }));
    expect(onUpdateQuantity).toHaveBeenCalledWith(sampleCart.items[0], 2);

    await user.click(screen.getByRole('button', { name: /Decrease quantity of Mysore Masala Dosa/i }));
    expect(onUpdateQuantity).toHaveBeenCalledWith(sampleCart.items[0], 0);

    await user.click(screen.getByRole('button', { name: /Remove Mysore Masala Dosa/i }));
    expect(onRemove).toHaveBeenCalledWith(sampleCart.items[0]);

    await user.click(screen.getByRole('button', { name: /^Clear$/i }));
    expect(onClear).toHaveBeenCalledTimes(1);

    await user.click(screen.getByTestId('review-order-btn'));
    expect(onReviewOrder).toHaveBeenCalledTimes(1);
  });

  it('blocks checkout and shows reason when an item is invalid', () => {
    const invalidCart: CartState = {
      ...sampleCart,
      has_invalid_items: true,
      items: [
        {
          ...sampleCart.items[0],
          eligible: false,
          invalid_reason: 'Contains excluded allergen: peanut',
        },
      ],
    };

    render(
      <Cart
        cart={invalidCart}
        onUpdateQuantity={vi.fn()}
        onRemove={vi.fn()}
        onClear={vi.fn()}
        onReviewOrder={vi.fn()}
      />,
    );

    expect(screen.getByText('Contains excluded allergen: peanut')).toBeInTheDocument();
    expect(screen.getByTestId('review-order-btn')).toBeDisabled();
  });
});
