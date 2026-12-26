import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ToolTrace } from './ToolTrace';

describe('ToolTrace', () => {
  it('renders collapsed summary and expands to show sanitized tool name, duration, and outcome', async () => {
    const user = userEvent.setup();
    render(
      <ToolTrace
        traces={[
          {
            id: 'c1',
            tool_name: 'search_restaurants',
            status: 'ok',
            duration_ms: 142,
            summary: 'Found 3 eligible matches',
            started_at: 1,
          },
          {
            id: 'c2',
            tool_name: 'add_to_cart',
            status: 'error',
            code: 'ALLERGEN_CONFLICT',
            duration_ms: 35,
            summary: 'Rejected peanut allergen',
            started_at: 2,
          },
        ]}
      />,
    );

    expect(screen.queryByText('search_restaurants')).not.toBeInTheDocument();
    await user.click(screen.getByTestId('tool-trace-toggle'));

    expect(screen.getByText('search_restaurants')).toBeInTheDocument();
    expect(screen.getByText('142 ms')).toBeInTheDocument();
    expect(screen.getByText('ALLERGEN_CONFLICT')).toBeInTheDocument();
    expect(screen.getByText('Rejected peanut allergen')).toBeInTheDocument();
  });
});
