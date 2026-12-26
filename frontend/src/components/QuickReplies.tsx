import React from 'react';
import { CONTEXTUAL_QUICK_REPLIES } from '../lib/constants';

interface QuickRepliesProps {
  onSelect: (prompt: string) => void;
  disabled?: boolean;
}

export const QuickReplies: React.FC<QuickRepliesProps> = ({ onSelect, disabled = false }) => {
  return (
    <div
      role="group"
      aria-label="Refine recommendations"
      className="flex flex-wrap gap-2 pt-1"
    >
      {CONTEXTUAL_QUICK_REPLIES.map((chip) => (
        <button
          key={chip.label}
          type="button"
          disabled={disabled}
          onClick={() => onSelect(chip.prompt)}
          className="rounded-full border border-line bg-surface px-3 py-1.5 text-xs font-medium text-ink transition hover:border-brand-500 hover:bg-brand-50 hover:text-brand-700 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {chip.label}
        </button>
      ))}
    </div>
  );
};
