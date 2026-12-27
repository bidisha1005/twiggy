import React, { useState } from 'react';
import { ArrowUpRight, Loader2, X } from 'lucide-react';
import { formatRupees } from '../lib/constants';

export interface BudgetOffer {
  needed?: number;
  cap: number;
  retryLabel?: string;
}

interface BudgetRaiseBannerProps {
  offer: BudgetOffer;
  pending: boolean;
  onRaise: (newBudget: number) => Promise<void>;
  onDismiss: () => void;
}

export const BudgetRaiseBanner: React.FC<BudgetRaiseBannerProps> = ({
  offer,
  pending,
  onRaise,
  onDismiss,
}) => {
  const defaultSuggested = offer.needed && offer.needed > offer.cap ? offer.needed : offer.cap + 100;
  const roundedUp = Math.ceil(defaultSuggested / 100) * 100;
  const [customValue, setCustomValue] = useState(String(roundedUp > defaultSuggested ? roundedUp : defaultSuggested));
  const [error, setError] = useState<string | null>(null);

  const handleCustomSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    const parsed = Number(customValue);
    if (!Number.isInteger(parsed) || parsed < 50 || parsed > 100000) {
      setError('Enter a whole rupee amount between ₹50 and ₹1,00,000.');
      return;
    }
    if (offer.needed && parsed < offer.needed) {
      setError(`Needs at least ${formatRupees(offer.needed)} to fit this cart.`);
      return;
    }
    await onRaise(parsed);
  };

  return (
    <div
      role="region"
      aria-label="Explicit budget update"
      className="rounded-2xl border border-amber-300 bg-amber-50 p-3.5 text-xs text-amber-950 shadow-card"
    >
      <div className="flex items-start justify-between gap-2">
        <div>
          <p className="font-semibold">
            {offer.needed
              ? `This needs ${formatRupees(offer.needed)} (current cap: ${formatRupees(offer.cap)})`
              : `Raise your budget above ${formatRupees(offer.cap)}?`}
          </p>
          <p className="mt-0.5 text-amber-900">
            Budgets stay strictly enforced until you explicitly approve an update.
          </p>
        </div>
        <button
          type="button"
          onClick={onDismiss}
          aria-label="Keep current budget"
          className="rounded p-1 text-amber-900 hover:bg-amber-100"
        >
          <X className="h-3.5 w-3.5" aria-hidden="true" />
        </button>
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-2">
        <button
          type="button"
          disabled={pending}
          onClick={() => void onRaise(defaultSuggested)}
          className="inline-flex items-center gap-1 rounded-xl bg-amber-900 px-3 py-1.5 font-semibold text-white transition hover:bg-amber-800 disabled:opacity-60"
        >
          {pending ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
          ) : (
            <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
          )}
          Raise to {formatRupees(defaultSuggested)}
          {offer.retryLabel ? ` & ${offer.retryLabel}` : ''}
        </button>

        {roundedUp > defaultSuggested && (
          <button
            type="button"
            disabled={pending}
            onClick={() => void onRaise(roundedUp)}
            className="rounded-xl border border-amber-400 bg-white px-3 py-1.5 font-semibold text-amber-950 transition hover:bg-amber-100 disabled:opacity-60"
          >
            Raise to {formatRupees(roundedUp)}
          </button>
        )}

        <form onSubmit={handleCustomSubmit} className="inline-flex items-center gap-1.5">
          <label htmlFor="quick-budget-input" className="sr-only">
            Custom budget amount in rupees
          </label>
          <input
            id="quick-budget-input"
            type="number"
            inputMode="numeric"
            step={1}
            min={50}
            max={100000}
            value={customValue}
            onChange={(e) => {
              setCustomValue(e.target.value);
              if (error) setError(null);
            }}
            className="w-24 rounded-lg border border-amber-300 bg-white px-2.5 py-1.5 text-xs tabular-nums text-ink"
          />
          <button
            type="submit"
            disabled={pending}
            className="rounded-lg border border-amber-400 bg-white px-2.5 py-1.5 font-semibold text-amber-950 hover:bg-amber-100 disabled:opacity-60"
          >
            Set
          </button>
        </form>

        <button
          type="button"
          disabled={pending}
          onClick={onDismiss}
          className="px-2 py-1.5 font-medium text-amber-900 underline-offset-2 hover:underline"
        >
          Keep {formatRupees(offer.cap)}
        </button>
      </div>

      {error && (
        <p role="alert" className="mt-1.5 text-xs text-red-700">
          {error}
        </p>
      )}
    </div>
  );
};
