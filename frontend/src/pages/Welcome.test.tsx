import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Welcome } from './Welcome';
import { api } from '../lib/api';
import type { UserProfile } from '../lib/types';

vi.mock('../lib/api', () => ({
  api: {
    guest: vi.fn(),
    login: vi.fn(),
    signup: vi.fn(),
  },
}));

const mockUser: UserProfile = {
  id: 'u-1',
  name: 'Ananya',
  city: 'Bengaluru',
  lat: 12.9716,
  lng: 77.5946,
  location_is_estimated: true,
  diet: 'veg',
  allergens: ['peanut'],
  budget: 300,
};

describe('Welcome', () => {
  it('starts an isolated session when clicking a one-click persona', async () => {
    const user = userEvent.setup();
    const onAuthenticated = vi.fn();
    vi.mocked(api.guest).mockResolvedValueOnce({
      user: mockUser,
      starter_message: 'Something spicy under ₹300',
    });

    render(<Welcome onAuthenticated={onAuthenticated} />);
    await user.click(screen.getByTestId('persona-ananya'));

    expect(api.guest).toHaveBeenCalledWith({ persona: 'ananya' });
    expect(onAuthenticated).toHaveBeenCalledWith(mockUser, 'Something spicy under ₹300');
  });

  it('validates login and signup fields inline', async () => {
    const user = userEvent.setup();
    render(<Welcome onAuthenticated={vi.fn()} />);

    await user.click(screen.getByRole('tab', { name: /Log in/i }));
    await user.click(screen.getByTestId('login-submit-btn'));
    expect(screen.getByRole('alert')).toHaveTextContent(/valid email/i);

    await user.click(screen.getByRole('tab', { name: /Sign up/i }));
    await user.type(screen.getByLabelText(/Full name/i), 'Test User');
    await user.type(screen.getByLabelText(/^Email$/i), 'test@example.com');
    await user.type(screen.getByLabelText(/Password/i), 'short');
    await user.click(screen.getByTestId('signup-submit-btn'));
    expect(screen.getByRole('alert')).toHaveTextContent(/8 characters/i);
  });
});
