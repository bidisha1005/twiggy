import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { DishCard, DishGrid } from './DishCard';
import type { DishRecommendation } from '../lib/types';

const baseDish: DishRecommendation = {
  dish_id: 'D0001',
  dish_name: 'Mysore Masala Dosa',
  restaurant_id: 'R001',
  restaurant_name: 'Chaat Hub 1',
  cuisine: 'South Indian',
  veg_type: 'veg',
  jain_friendly: false,
  spice_level: 4,
  allergens: [],
  price: 343,
  rating: 4.5,
  eta_minutes: 18,
  is_open: true,
};

describe('DishCard', () => {
  it('renders required fields and "No matching allergens listed" when clean', async () => {
    const user = userEvent.setup();
    const onAdd = vi.fn();
    render(<DishCard dish={baseDish} onAdd={onAdd} />);

    expect(screen.getByText('Mysore Masala Dosa')).toBeInTheDocument();
    expect(screen.getByText('Chaat Hub 1')).toBeInTheDocument();
    expect(screen.getByText('₹343')).toBeInTheDocument();
    expect(screen.getByText('18 min')).toBeInTheDocument();
    expect(screen.getByText('4.5')).toBeInTheDocument();
    expect(screen.getByText('Veg')).toBeInTheDocument();
    expect(screen.getByText(/Spice 4\/5/)).toBeInTheDocument();
    expect(screen.getByText('No matching allergens listed')).toBeInTheDocument();

    await user.click(screen.getByTestId('add-dish-D0001'));
    expect(onAdd).toHaveBeenCalledWith(baseDish);
  });

  it('supports spice 0, Jain badge, listed allergens, and closed state', () => {
    render(
      <DishCard
        dish={{
          ...baseDish,
          dish_id: 'D0003',
          dish_name: 'Rava Upma',
          jain_friendly: true,
          spice_level: 0,
          allergens: ['gluten', 'tree_nut'],
          is_open: false,
        }}
        onAdd={vi.fn()}
      />,
    );

    expect(screen.getByText('Jain')).toBeInTheDocument();
    expect(screen.getByText(/Spice 0\/5/)).toBeInTheDocument();
    expect(screen.getByText(/Gluten, Tree nut/)).toBeInTheDocument();
    expect(screen.getByTestId('add-dish-D0003')).toBeDisabled();
  });

  it('shows up to 3 options initially in DishGrid and expands on click', async () => {
    const user = userEvent.setup();
    const dishes: DishRecommendation[] = [1, 2, 3, 4, 5].map((n) => ({
      ...baseDish,
      dish_id: `D000${n}`,
      dish_name: `Dish ${n}`,
    }));
    render(<DishGrid dishes={dishes} onAdd={vi.fn()} />);

    expect(screen.getByText('Dish 1')).toBeInTheDocument();
    expect(screen.getByText('Dish 3')).toBeInTheDocument();
    expect(screen.queryByText('Dish 4')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Show 2 more options/i }));
    expect(screen.getByText('Dish 4')).toBeInTheDocument();
    expect(screen.getByText('Dish 5')).toBeInTheDocument();
  });
});
