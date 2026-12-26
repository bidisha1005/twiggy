import React, { useEffect, useState } from 'react';
import {
  Ban,
  CheckCircle2,
  Circle,
  Loader2,
  PackageCheck,
  RefreshCw,
} from 'lucide-react';
import { api } from '../lib/api';
import { ORDER_STEPS, formatRupees } from '../lib/constants';
import type { OrderStatusPayload } from '../lib/types';

interface OrderTrackerProps {
  initialOrder: OrderStatusPayload;
  onOrderUpdate?: (order: OrderStatusPayload) => void;
  pollIntervalMs?: number;
}

const TERMINAL_STATUSES = new Set(['DELIVERED', 'CANCELLED']);
const CANCELLABLE_STATUSES = new Set(['PLACED', 'ACCEPTED']);

export const OrderTracker: React.FC<OrderTrackerProps> = ({
  initialOrder,
  onOrderUpdate,
  pollIntervalMs = 5000,
}) => {
  const [order, setOrder] = useState<OrderStatusPayload>(initialOrder);
  const [cancelling, setCancelling] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  useEffect(() => {
    setOrder(initialOrder);
  }, [initialOrder]);

  const isTerminal = TERMINAL_STATUSES.has(order.status);
  const canCancel = CANCELLABLE_STATUSES.has(order.status) && order.cancellable !== false;

  useEffect(() => {
    if (isTerminal) return;
    let active = true;
    const interval = window.setInterval(async () => {
      try {
        setRefreshing(true);
        const latest = await api.trackOrder(order.order_id);
        if (!active) return;
        setOrder(latest);
        onOrderUpdate?.(latest);
        setError(null);
      } catch {
        // Silent retry on next poll tick
      } finally {
        if (active) setRefreshing(false);
      }
    }, pollIntervalMs);

    return () => {
      active = false;
      window.clearInterval(interval);
    };
  }, [order.order_id, isTerminal, onOrderUpdate, pollIntervalMs]);

  const handleCancel = async () => {
    setCancelling(true);
    setError(null);
    try {
      const updated = await api.cancelOrder(order.order_id);
      setOrder(updated);
      onOrderUpdate?.(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not cancel this order.');
      try {
        const refreshed = await api.trackOrder(order.order_id);
        setOrder(refreshed);
        onOrderUpdate?.(refreshed);
      } catch {
        // ignore secondary error
      }
    } finally {
      setCancelling(false);
    }
  };

  const currentIdx = ORDER_STEPS.findIndex((step) => step.status === order.status);

  return (
    <section
      aria-label={`Order ${order.order_id} status`}
      data-testid={`order-tracker-${order.order_id}`}
      className="mt-2.5 rounded-2xl border border-line bg-surface p-4 shadow-card"
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="flex items-center gap-1.5">
            {order.status === 'CANCELLED' ? (
              <Ban className="h-4 w-4 text-red-700" aria-hidden="true" />
            ) : (
              <PackageCheck className="h-4 w-4 text-emerald-700" aria-hidden="true" />
            )}
            <h3 className="text-sm font-semibold text-ink">
              Order {order.order_id.slice(0, 8)}
            </h3>
          </div>
          {order.restaurant_name && (
            <p className="mt-0.5 text-xs text-ink-muted">{order.restaurant_name}</p>
          )}
        </div>
        <div className="flex items-center gap-2">
          <span
            data-testid="order-status-badge"
            className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
              order.status === 'CANCELLED'
                ? 'bg-red-100 text-red-900'
                : order.status === 'DELIVERED'
                  ? 'bg-emerald-100 text-emerald-900'
                  : 'bg-brand-50 text-brand-700'
            }`}
          >
            {refreshing && !isTerminal && (
              <RefreshCw className="h-3 w-3 animate-spin" aria-hidden="true" />
            )}
            {order.status.replace(/_/g, ' ')}
          </span>
          <span className="text-sm font-bold tabular-nums text-ink">
            {formatRupees(order.total)}
          </span>
        </div>
      </div>

      {order.status === 'CANCELLED' ? (
        <p className="mt-3 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-900">
          This order was cancelled. No further status updates will occur.
        </p>
      ) : (
        <ol className="mt-3 grid grid-cols-1 gap-1.5 sm:grid-cols-5" aria-label="Order progress">
          {ORDER_STEPS.map((step, idx) => {
            const done = currentIdx >= idx;
            const current = currentIdx === idx;
            return (
              <li
                key={step.status}
                className={`flex items-center gap-1.5 rounded-lg border px-2 py-1.5 text-[11px] sm:flex-col sm:items-start sm:gap-1 ${
                  current
                    ? 'border-brand-500 bg-brand-50 font-semibold text-brand-700'
                    : done
                      ? 'border-emerald-200 bg-emerald-50 text-emerald-900'
                      : 'border-line bg-canvas/50 text-ink-subtle'
                }`}
              >
                {done ? (
                  <CheckCircle2 className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                ) : (
                  <Circle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                )}
                <span>{step.label}</span>
              </li>
            );
          })}
        </ol>
      )}

      {error && (
        <p role="alert" className="mt-2.5 rounded-lg bg-red-50 px-3 py-2 text-xs text-red-900">
          {error}
        </p>
      )}

      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-line pt-2.5 text-xs text-ink-muted">
        <span>
          {isTerminal
            ? 'Final status reached'
            : 'Auto-updating every 5 seconds'}
        </span>
        {!isTerminal && (
          <button
            type="button"
            disabled={!canCancel || cancelling}
            onClick={handleCancel}
            data-testid="cancel-order-btn"
            className="inline-flex items-center gap-1 rounded-xl border border-red-300 bg-surface px-3 py-1.5 text-xs font-semibold text-red-800 hover:bg-red-50 disabled:cursor-not-allowed disabled:border-line disabled:text-ink-subtle"
          >
            {cancelling && <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />}
            {canCancel ? 'Cancel order' : 'Too late to cancel'}
          </button>
        )}
      </div>
    </section>
  );
};
