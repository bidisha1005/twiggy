import React from 'react';
import {
  AlertTriangle,
  Clock,
  Loader2,
  Minus,
  Plus,
  ShoppingBag,
  Trash2,
} from 'lucide-react';
import { formatRupees } from '../lib/constants';
import type { CartItem, CartState } from '../lib/types';

interface CartProps {
  cart: CartState;
  pending?: boolean;
  onUpdateQuantity: (item: CartItem, nextQuantity: number) => void;
  onRemove: (item: CartItem) => void;
  onClear: () => void;
  onReviewOrder: () => void;
}

export const Cart: React.FC<CartProps> = ({
  cart,
  pending = false,
  onUpdateQuantity,
  onRemove,
  onClear,
  onReviewOrder,
}) => {
  const isEmpty = cart.items.length === 0;
  const effectiveCap = cart.effective_cap ?? cart.budget;
  const overBudget = cart.remaining_budget < 0;
  const hasInvalid = Boolean(
    cart.has_invalid_items ||
      cart.items.some((item) => item.eligible === false) ||
      (cart.invalid_items && cart.invalid_items.length > 0),
  );
  const closedRestaurant = cart.restaurant_is_open === false;
  const checkoutBlocked = isEmpty || pending || hasInvalid || closedRestaurant;

  return (
    <div className="flex h-full flex-col bg-surface" aria-label="Your cart">
      <div className="flex items-center justify-between border-b border-line px-4 py-3.5">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <ShoppingBag className="h-4 w-4 text-brand-600" aria-hidden="true" />
            <h2 className="text-base font-semibold text-ink">Your cart</h2>
            <span className="rounded-full bg-canvas px-2 py-0.5 text-[11px] font-medium tabular-nums text-ink-muted">
              v{cart.version}
            </span>
          </div>
          {cart.restaurant_name && (
            <p className="mt-0.5 truncate text-xs text-ink-muted">
              {cart.restaurant_name}
              {closedRestaurant && (
                <span className="ml-1.5 rounded bg-red-100 px-1.5 py-0.5 text-[10px] font-semibold text-red-900">
                  Closed
                </span>
              )}
            </p>
          )}
        </div>
        {!isEmpty && (
          <button
            type="button"
            disabled={pending}
            onClick={onClear}
            className="rounded-lg px-2 py-1 text-xs font-medium text-ink-muted hover:bg-red-50 hover:text-red-800 disabled:opacity-50"
          >
            Clear
          </button>
        )}
      </div>

      <div className="nice-scroll flex-1 overflow-y-auto px-4 py-3">
        {isEmpty ? (
          <div className="flex h-full min-h-[180px] flex-col items-center justify-center rounded-2xl border border-dashed border-line bg-canvas/60 p-6 text-center">
            <ShoppingBag className="h-8 w-8 text-ink-subtle" aria-hidden="true" />
            <p className="mt-2 text-sm font-medium text-ink">Your cart is empty</p>
            <p className="mt-1 text-xs text-ink-muted">
              Ask Genie for a craving or tap a starter chip to discover dishes.
            </p>
          </div>
        ) : (
          <ul className="space-y-3" aria-label="Cart items">
            {cart.items.map((item) => {
              const invalid = item.eligible === false || Boolean(item.invalid_reason);
              return (
                <li
                  key={item.dish_id}
                  data-testid={`cart-item-${item.dish_id}`}
                  className={`rounded-xl border p-3 ${
                    invalid ? 'border-red-300 bg-red-50' : 'border-line bg-canvas/40'
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium text-ink">{item.dish_name}</p>
                      <p className="text-xs tabular-nums text-ink-muted">
                        {formatRupees(item.unit_price)} each
                      </p>
                    </div>
                    <span className="shrink-0 text-sm font-semibold tabular-nums text-ink">
                      {formatRupees(item.line_total)}
                    </span>
                  </div>

                  {invalid && (
                    <div
                      role="alert"
                      className="mt-2 flex items-start gap-1.5 rounded-lg bg-red-100 px-2 py-1.5 text-xs text-red-900"
                    >
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                      <span>
                        {item.invalid_reason || 'No longer matches your updated preferences.'}
                      </span>
                    </div>
                  )}

                  <div className="mt-2.5 flex items-center justify-between gap-2">
                    <div
                      className="inline-flex items-center rounded-lg border border-line bg-surface"
                      role="group"
                      aria-label={`Quantity for ${item.dish_name}`}
                    >
                      <button
                        type="button"
                        disabled={pending}
                        aria-label={`Decrease quantity of ${item.dish_name}`}
                        onClick={() => onUpdateQuantity(item, item.quantity - 1)}
                        className="px-2.5 py-1.5 text-ink hover:bg-canvas disabled:opacity-50"
                      >
                        <Minus className="h-3.5 w-3.5" aria-hidden="true" />
                      </button>
                      <span
                        data-testid={`cart-qty-${item.dish_id}`}
                        className="min-w-[2rem] text-center text-xs font-semibold tabular-nums text-ink"
                      >
                        {item.quantity}
                      </span>
                      <button
                        type="button"
                        disabled={pending}
                        aria-label={`Increase quantity of ${item.dish_name}`}
                        onClick={() => onUpdateQuantity(item, item.quantity + 1)}
                        className="px-2.5 py-1.5 text-ink hover:bg-canvas disabled:opacity-50"
                      >
                        <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                      </button>
                    </div>
                    <button
                      type="button"
                      disabled={pending}
                      aria-label={`Remove ${item.dish_name}`}
                      onClick={() => onRemove(item)}
                      className="inline-flex items-center gap-1 rounded-lg px-2 py-1.5 text-xs font-medium text-ink-muted hover:bg-red-100 hover:text-red-900 disabled:opacity-50"
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                      Remove
                    </button>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </div>

      <div className="space-y-3 border-t border-line bg-canvas/50 px-4 py-3.5">
        <div className="space-y-1.5 text-xs">
          {cart.eta_minutes !== null && cart.eta_minutes !== undefined && !isEmpty && (
            <div className="flex items-center justify-between text-ink-muted">
              <span className="inline-flex items-center gap-1">
                <Clock className="h-3.5 w-3.5" aria-hidden="true" />
                Estimated ETA
              </span>
              <span className="font-medium tabular-nums text-ink">{cart.eta_minutes} min</span>
            </div>
          )}
          <div className="flex items-center justify-between text-ink-muted">
            <span>
              {cart.active_max_total !== null && cart.active_max_total !== undefined
                ? `Active cap (request)`
                : `Budget`}
            </span>
            <span className="font-medium tabular-nums text-ink">{formatRupees(effectiveCap)}</span>
          </div>
          <div className="flex items-center justify-between text-ink-muted">
            <span>Remaining budget</span>
            <span
              className={`font-semibold tabular-nums ${
                overBudget ? 'text-red-800' : 'text-emerald-800'
              }`}
            >
              {overBudget ? `Over by ${formatRupees(Math.abs(cart.remaining_budget))}` : formatRupees(cart.remaining_budget)}
            </span>
          </div>
          <div className="flex items-center justify-between border-t border-line pt-2 text-sm font-bold text-ink">
            <span>Total</span>
            <span data-testid="cart-total" className="tabular-nums">
              {formatRupees(cart.total)}
            </span>
          </div>
        </div>

        {(hasInvalid || closedRestaurant) && (
          <p role="alert" className="rounded-lg bg-red-100 px-2.5 py-2 text-xs text-red-900">
            {closedRestaurant
              ? 'This restaurant is currently closed. Remove items or choose another open restaurant.'
              : 'Remove flagged items before reviewing your order.'}
          </p>
        )}

        <button
          type="button"
          disabled={checkoutBlocked}
          onClick={onReviewOrder}
          data-testid="review-order-btn"
          className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-brand-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-brand-700 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {pending && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
          Review &amp; approve order
        </button>
      </div>
    </div>
  );
};
