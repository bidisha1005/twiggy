import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Loader2,
  MapPin,
  ShieldAlert,
  XCircle,
} from 'lucide-react';
import { formatRupees } from '../lib/constants';
import type { OrderPreview } from '../lib/types';

interface PreviewProps {
  preview: OrderPreview;
  isStale?: boolean;
  pending?: boolean;
  onApprove: (confirmationId: string) => void;
  onCancel: (confirmationId: string) => void;
}

export const Preview: React.FC<PreviewProps> = ({
  preview,
  isStale = false,
  pending = false,
  onApprove,
  onCancel,
}) => {
  const [now, setNow] = useState(() => Date.now());
  const expiresMs = new Date(preview.expires_at).getTime();
  const secondsLeft = Math.max(0, Math.ceil((expiresMs - now) / 1000));
  const expired = Number.isFinite(expiresMs) && secondsLeft <= 0;
  const disabled = isStale || Boolean(preview.invalidated) || expired || pending;
  const isStageTwo = preview.stage === 2;
  const isHighValue = preview.requires_second_confirmation || preview.total > 2000;

  useEffect(() => {
    if (isStale || preview.invalidated || expired) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [isStale, preview.invalidated, expired]);

  const mins = Math.floor(secondsLeft / 60);
  const secs = String(secondsLeft % 60).padStart(2, '0');

  return (
    <section
      aria-label={isStageTwo ? 'Second approval required' : 'Order preview'}
      data-testid={`preview-card-${preview.confirmation_id}`}
      className={`mt-2.5 overflow-hidden rounded-2xl border shadow-card ${
        isStale || preview.invalidated || expired
          ? 'border-line bg-canvas/70 opacity-75'
          : isStageTwo
            ? 'border-amber-500 bg-surface'
            : 'border-brand-500/50 bg-surface'
      }`}
    >
      {isHighValue && !isStale && !preview.invalidated && (
        <div
          role="alert"
          data-testid="high-value-warning"
          className={`flex items-start gap-2.5 px-4 py-2.5 text-xs font-medium ${
            isStageTwo
              ? 'bg-amber-600 text-white'
              : 'border-b border-amber-300 bg-amber-50 text-amber-950'
          }`}
        >
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>
            {isStageTwo
              ? `Final confirmation (Stage 2 of 2): Orders above ₹2,000 require a separate second approval. Confirm placing ${formatRupees(preview.total)}?`
              : 'High-value order above ₹2,000: After your first approval, a distinct second confirmation step will be required before placing.'}
          </span>
        </div>
      )}

      <div className="p-4">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold text-ink">
              {isStageTwo ? 'Confirm high-value order' : 'Order preview'}
            </h3>
            {preview.restaurant_name && (
              <p className="text-xs text-ink-muted">{preview.restaurant_name}</p>
            )}
          </div>
          <span
            className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
              isStale || preview.invalidated
                ? 'bg-stone-200 text-stone-800'
                : expired
                  ? 'bg-red-100 text-red-900'
                  : 'bg-teal-50 text-teal-900'
            }`}
          >
            {isStale || preview.invalidated ? (
              'Superseded'
            ) : expired ? (
              'Expired'
            ) : (
              <>
                <Clock className="h-3 w-3" aria-hidden="true" />
                Expires in {mins}:{secs}
              </>
            )}
          </span>
        </div>

        <ul className="mt-3 divide-y divide-line rounded-xl border border-line bg-canvas/50 px-3">
          {preview.items.map((item) => (
            <li
              key={item.dish_id}
              className="flex items-center justify-between gap-2 py-2 text-xs"
            >
              <span className="min-w-0 truncate text-ink">
                <span className="font-semibold tabular-nums">{item.quantity}×</span>{' '}
                {item.dish_name}
              </span>
              <span className="shrink-0 font-medium tabular-nums text-ink">
                {formatRupees(item.line_total)}
              </span>
            </li>
          ))}
        </ul>

        <div className="mt-3 space-y-1 text-xs text-ink-muted">
          {preview.address && (
            <p className="flex items-start gap-1.5">
              <MapPin className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span>
                {preview.address}
                {preview.location_is_estimated && (
                  <span className="ml-1.5 rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-900">
                    Estimated
                  </span>
                )}
              </span>
            </p>
          )}
          <p className="flex items-center gap-1.5 tabular-nums">
            <Clock className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            Estimated ETA: {preview.eta_minutes} min
          </p>
        </div>

        <div className="mt-3 flex items-center justify-between border-t border-line pt-3">
          <span className="text-sm font-semibold text-ink">Total (no extra fees)</span>
          <span className="text-base font-bold tabular-nums text-ink">
            {formatRupees(preview.total)}
          </span>
        </div>

        {(isStale || preview.invalidated || expired) && (
          <p className="mt-2 flex items-center gap-1.5 text-xs text-ink-muted">
            <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            This preview can no longer be approved. Ask Genie for a fresh preview.
          </p>
        )}

        <div className="mt-3.5 flex flex-wrap gap-2">
          <button
            type="button"
            disabled={disabled}
            onClick={() => onApprove(preview.confirmation_id)}
            data-testid={`approve-preview-${preview.stage}`}
            className={`inline-flex flex-1 items-center justify-center gap-1.5 rounded-xl px-4 py-2 text-xs font-semibold text-white transition disabled:cursor-not-allowed disabled:opacity-50 ${
              isStageTwo
                ? 'bg-amber-600 hover:bg-amber-700'
                : 'bg-emerald-700 hover:bg-emerald-800'
            }`}
          >
            {pending ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
            ) : (
              <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
            )}
            {isStageTwo
              ? `Final approve · ${formatRupees(preview.total)}`
              : `Approve · ${formatRupees(preview.total)}`}
          </button>
          <button
            type="button"
            disabled={disabled}
            onClick={() => onCancel(preview.confirmation_id)}
            data-testid="cancel-preview-btn"
            className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-line bg-surface px-4 py-2 text-xs font-semibold text-ink hover:bg-canvas disabled:cursor-not-allowed disabled:opacity-50"
          >
            <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
            Cancel
          </button>
        </div>
      </div>
    </section>
  );
};
