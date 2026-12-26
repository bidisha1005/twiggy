import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { InlineMarkdown } from './InlineMarkdown';

describe('InlineMarkdown', () => {
  it('renders bold, italic, and code spans without raw asterisks', () => {
    const { container } = render(
      <InlineMarkdown text="No desserts **without dairy**, try *fresh* `Peanut Chikki`." />,
    );
    expect(container.querySelector('strong')?.textContent).toBe('without dairy');
    expect(container.querySelector('em')?.textContent).toBe('fresh');
    expect(container.querySelector('code')?.textContent).toBe('Peanut Chikki');
    expect(container.textContent).not.toContain('**');
    expect(screen.getByText('without dairy')).toBeInTheDocument();
  });

  it('renders GFM markdown tables cleanly inside a scrollable wrapper', () => {
    const md = [
      'Dessert picks (veg, dairy-free)',
      '',
      '| # | Dish (restaurant) | Price | Rating |',
      '|---|-------------------|------:|-------:|',
      '| 1 | **Peanut Chikki** – Biryani Express 31 | ₹124 | 4.5 |',
      '| 2 | Peanut Chikki – Desi Cafe 55 | ₹100 | 4.7 |',
      '',
      'Which one would you like?',
    ].join('\n');

    const { container } = render(<InlineMarkdown text={md} />);
    expect(container.querySelector('table')).toBeInTheDocument();
    expect(container.querySelectorAll('thead th')).toHaveLength(4);
    expect(container.querySelectorAll('tbody tr')).toHaveLength(2);
    expect(container.querySelector('tbody strong')?.textContent).toBe('Peanut Chikki');
    expect(container.textContent).not.toContain('|---|');
    expect(container.querySelector('.overflow-x-auto')).toBeInTheDocument();
  });

  it('renders headings, bullet/ordered lists, blockquotes, hr, and code blocks', () => {
    const md = [
      '## Top Picks',
      '- **First** option',
      '- Second option',
      '',
      '1. Step one',
      '2. Step two',
      '',
      '> Verify allergens with the restaurant.',
      '',
      '---',
      '',
      '```',
      'order_id: ORD-123',
      '```',
    ].join('\n');

    const { container } = render(<InlineMarkdown text={md} />);
    expect(screen.getByText('Top Picks')).toBeInTheDocument();
    expect(container.querySelectorAll('ul li')).toHaveLength(2);
    expect(container.querySelectorAll('ol li')).toHaveLength(2);
    expect(container.querySelector('blockquote')?.textContent).toContain('Verify allergens');
    expect(container.querySelector('hr')).toBeInTheDocument();
    expect(container.querySelector('pre code')?.textContent).toBe('order_id: ORD-123');
  });

  it('renders raw HTML as harmless text instead of executing it', () => {
    const { container } = render(
      <InlineMarkdown text="Safe <script>alert(1)</script> text" />,
    );
    expect(container.querySelector('script')).toBeNull();
    expect(container.textContent).toContain('<script>alert(1)</script>');
  });
});
