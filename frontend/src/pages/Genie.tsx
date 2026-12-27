import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  Loader2,
  LogOut,
  MapPin,
  Send,
  Settings2,
  ShoppingBag,
  Sparkles,
  Square,
  X,
} from 'lucide-react';
import { BudgetRaiseBanner, type BudgetOffer } from '../components/BudgetRaiseBanner';
import { Cart } from '../components/Cart';
import { DishGrid } from '../components/DishCard';
import { InlineMarkdown } from '../components/InlineMarkdown';
import { OrderTracker } from '../components/OrderTracker';
import { Preview } from '../components/Preview';
import { Profile } from '../components/Profile';
import { QuickReplies } from '../components/QuickReplies';
import { ToolTrace } from '../components/ToolTrace';
import {
  ApiError,
  api,
  normalizeCart,
  normalizeDish,
  normalizeOrder,
  normalizePreview,
} from '../lib/api';
import {
  CUISINES,
  ROTATING_PLACEHOLDERS_DEFAULT,
  STARTER_CHIPS,
  allergenLabel,
  dietLabel,
  formatRupees,
} from '../lib/constants';
import { streamChat } from '../lib/stream';
import type {
  CartItem,
  CartState,
  ChatActionPayload,
  ChatMessage,
  DishRecommendation,
  OrderPreview,
  OrderStatusPayload,
  ProfilePatchPayload,
  SseEvent,
  ToolTraceEntry,
  UserProfile,
} from '../lib/types';

interface GenieProps {
  initialUser: UserProfile;
  initialStarter?: string | null;
  onLogout: () => void;
  onUserUpdated: (user: UserProfile) => void;
}

function emptyCart(budget: number): CartState {
  return {
    restaurant_id: null,
    restaurant_name: null,
    restaurant_is_open: true,
    items: [],
    version: 1,
    total: 0,
    budget,
    effective_cap: budget,
    remaining_budget: budget,
    eta_minutes: null,
    has_invalid_items: false,
    invalid_items: [],
  };
}

function makeId(prefix: string): string {
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
}

export const Genie: React.FC<GenieProps> = ({
  initialUser,
  initialStarter = null,
  onLogout,
  onUserUpdated,
}) => {
  const [user, setUser] = useState<UserProfile>(initialUser);
  const [cart, setCart] = useState<CartState>(() => emptyCart(initialUser.budget));
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState('');
  const [inputFocused, setInputFocused] = useState(false);
  const [placeholderIdx, setPlaceholderIdx] = useState(0);
  const [streaming, setStreaming] = useState(false);
  const [cartPending, setCartPending] = useState(false);
  const [addingDishId, setAddingDishId] = useState<string | null>(null);
  const [profileOpen, setProfileOpen] = useState(false);
  const [cartDrawerOpen, setCartDrawerOpen] = useState(false);
  const [globalError, setGlobalError] = useState<string | null>(null);
  const [budgetOffer, setBudgetOffer] = useState<BudgetOffer | null>(null);
  const [budgetRetryFn, setBudgetRetryFn] = useState<(() => Promise<void>) | null>(null);
  const [activeConfirmationId, setActiveConfirmationId] = useState<string | null>(null);
  const [hasRecommendations, setHasRecommendations] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);

  const abortRef = useRef<AbortController | null>(null);
  const conversationIdRef = useRef<string | undefined>(undefined);
  const endRef = useRef<HTMLDivElement | null>(null);
  const starterSentRef = useRef(false);

  const refreshCart = useCallback(
    async (fallbackBudget = user.budget) => {
      try {
        const nextCart = await api.getCart(fallbackBudget);
        setCart(nextCart);
      } catch {
        // leave current cart visible if offline
      }
    },
    [user.budget],
  );

  useEffect(() => {
    refreshCart(initialUser.budget);
  }, [initialUser.id, initialUser.budget, refreshCart]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [messages.length, streaming]);

  // Rotate placeholder ONLY while empty & unfocused
  const hasItems = cart.items.length > 0;
  const activePlaceholder = hasItems
    ? 'Make it two or review your cart'
    : hasRecommendations
      ? 'Choose a dish or ask for changes'
      : ROTATING_PLACEHOLDERS_DEFAULT[placeholderIdx % ROTATING_PLACEHOLDERS_DEFAULT.length];

  useEffect(() => {
    if (input.length > 0 || inputFocused || hasItems || hasRecommendations) return;
    const timer = window.setInterval(() => {
      setPlaceholderIdx((prev) => (prev + 1) % ROTATING_PLACEHOLDERS_DEFAULT.length);
    }, 3500);
    return () => window.clearInterval(timer);
  }, [input, inputFocused, hasItems, hasRecommendations]);

  // Close mobile cart drawer on Escape
  useEffect(() => {
    if (!cartDrawerOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setCartDrawerOpen(false);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [cartDrawerOpen]);

  // Abort in-flight stream on unmount
  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  const invalidatePreviousPreviews = useCallback((exceptConfirmationId?: string | null) => {
    setMessages((prev) =>
      prev.map((m) =>
        m.preview && m.preview.confirmation_id !== exceptConfirmationId
          ? { ...m, preview: { ...m.preview, invalidated: true } }
          : m,
      ),
    );
  }, []);

  const runStream = useCallback(
    async ({
      userText,
      action,
      restoreInputOnError,
    }: {
      userText?: string;
      action?: ChatActionPayload;
      restoreInputOnError?: string;
    }) => {
      // Cancel any stale stream
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      setGlobalError(null);
      setStreaming(true);

      const assistantId = makeId('assistant');
      const nowIso = new Date().toISOString();

      setMessages((prev) => [
        ...prev,
        ...(userText
          ? [{ id: makeId('user'), role: 'user' as const, text: userText, timestamp: nowIso }]
          : []),
        { id: assistantId, role: 'assistant' as const, text: '', timestamp: nowIso, traces: [] },
      ]);

      const patchAssistant = (updater: (msg: ChatMessage) => ChatMessage) => {
        setMessages((prev) => prev.map((m) => (m.id === assistantId ? updater(m) : m)));
      };

      let assistantTextBuffer = '';

      const handleEvent = (evt: SseEvent) => {
        const d = evt.data;
        switch (evt.event) {
          case 'text_delta': {
            const delta = String(d.text ?? d.delta ?? d.content ?? '');
            if (delta) {
              assistantTextBuffer += delta;
              patchAssistant((m) => ({ ...m, text: m.text + delta }));
            }
            break;
          }
          case 'tool_start': {
            const trace: ToolTraceEntry = {
              id: String(d.tool_call_id ?? d.call_id ?? d.id ?? evt.id ?? makeId('tool')),
              tool_name: String(d.tool_name ?? d.name ?? d.tool ?? 'tool'),
              status: 'running',
              started_at: Date.now(),
            };
            patchAssistant((m) => ({
              ...m,
              traces: [...(m.traces ?? []), trace],
            }));
            break;
          }
          case 'tool_end': {
            const callId = String(d.tool_call_id ?? d.call_id ?? d.id ?? '');
            const toolName = String(d.tool_name ?? d.name ?? d.tool ?? '');
            const ok = d.ok !== false && d.status !== 'error';
            patchAssistant((m) => {
              const traces = [...(m.traces ?? [])];
              const idx = traces.findIndex(
                (t) =>
                  (callId && t.id === callId) ||
                  (!callId && toolName && t.tool_name === toolName && t.status === 'running'),
              );
              const duration =
                typeof d.duration_ms === 'number'
                  ? Math.round(d.duration_ms)
                  : idx >= 0
                    ? Date.now() - traces[idx].started_at
                    : undefined;
              const updatedEntry: ToolTraceEntry = {
                id: idx >= 0 ? traces[idx].id : callId || makeId('tool'),
                tool_name: idx >= 0 ? traces[idx].tool_name : toolName || 'tool',
                status: ok ? 'ok' : 'error',
                duration_ms: duration,
                code: typeof d.code === 'string' ? d.code : undefined,
                summary: typeof d.summary === 'string' ? d.summary : undefined,
                started_at: idx >= 0 ? traces[idx].started_at : Date.now(),
              };
              if (idx >= 0) traces[idx] = updatedEntry;
              else traces.push(updatedEntry);
              return { ...m, traces };
            });
            if (!ok && d.code === 'BUDGET_EXCEEDED') {
              const needed =
                typeof d.prospective_total === 'number'
                  ? Math.ceil(d.prospective_total)
                  : undefined;
              const cap =
                typeof d.cap === 'number' ? Math.floor(d.cap) : user.budget;
              setBudgetOffer({ needed, cap });
              setBudgetRetryFn(null);
            }
            break;
          }
          case 'recommendations': {
            const fallbackRestaurant =
              d.restaurant && typeof d.restaurant === 'object'
                ? (d.restaurant as { id?: string; name?: string; cuisine?: string; is_open?: boolean; open_hours?: string; rating?: number })
                : undefined;
            const rawList = Array.isArray(d.results)
              ? d.results
              : Array.isArray(d.items)
                ? d.items
                : Array.isArray(d.recommendations)
                  ? d.recommendations
                  : Array.isArray(d.dishes)
                    ? d.dishes
                    : [];
            const dishes: DishRecommendation[] = rawList.map((item) =>
              normalizeDish(item as Record<string, unknown>, fallbackRestaurant),
            );
            if (dishes.length > 0) {
              setHasRecommendations(true);
            }
            patchAssistant((m) => ({
              ...m,
              recommendations: dishes,
              showQuickReplies: dishes.length > 0,
            }));
            break;
          }
          case 'cart': {
            const nextCart = normalizeCart(d, user.budget);
            setCart(nextCart);
            invalidatePreviousPreviews(null);
            setActiveConfirmationId(null);
            break;
          }
          case 'preview': {
            const preview = normalizePreview(d);
            invalidatePreviousPreviews(preview.confirmation_id);
            setActiveConfirmationId(preview.confirmation_id);
            patchAssistant((m) => ({ ...m, preview }));
            break;
          }
          case 'order': {
            const order = normalizeOrder(d);
            invalidatePreviousPreviews(null);
            setActiveConfirmationId(null);
            setCart(emptyCart(user.budget));
            patchAssistant((m) => ({ ...m, order }));
            break;
          }
          case 'error': {
            const errMsg = String(d.message ?? 'Something went wrong while processing your request.');
            if (d.code === 'SECOND_CONFIRMATION_REQUIRED' && d.confirmation_id) {
              const stage2 = normalizePreview({ ...d, stage: 2, requires_second_confirmation: true });
              invalidatePreviousPreviews(stage2.confirmation_id);
              setActiveConfirmationId(stage2.confirmation_id);
              patchAssistant((m) => ({
                ...m,
                text: m.text || errMsg,
                preview: stage2,
              }));
            } else {
              patchAssistant((m) => ({
                ...m,
                text: m.text ? `${m.text}\n${errMsg}` : errMsg,
                error: true,
              }));
            }
            break;
          }
          case 'done': {
            if (typeof d.conversation_id === 'string' && d.conversation_id) {
              conversationIdRef.current = d.conversation_id;
            }
            if (/(exceeds?|over).*budget|(?:increase|raise).*budget/i.test(assistantTextBuffer)) {
              const amounts = Array.from(assistantTextBuffer.matchAll(/₹\s*(\d[\d,]*)/g))
                .map((match) => Number(match[1].replace(/,/g, '')))
                .filter((n) => Number.isFinite(n) && n > user.budget);
              const suggestedNeeded = amounts.length > 0 ? Math.max(...amounts) : undefined;
              setBudgetOffer((prev) =>
                prev ?? {
                  needed: suggestedNeeded,
                  cap: user.budget,
                },
              );
            }
            break;
          }
        }
      };

      try {
        await streamChat({
          message: userText,
          action,
          conversationId: conversationIdRef.current,
          signal: controller.signal,
          onEvent: handleEvent,
          onConnectionError: () => {
            refreshCart(user.budget);
          },
        });
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') {
          patchAssistant((m) => ({
            ...m,
            text: m.text || 'Cancelled.',
          }));
          return;
        }
        const message = err instanceof Error ? err.message : 'Connection error. Please try again.';
        setGlobalError(message);
        if (restoreInputOnError !== undefined) {
          setInput(restoreInputOnError);
        }
        patchAssistant((m) => ({
          ...m,
          text: m.text || message,
          error: true,
        }));
      } finally {
        if (abortRef.current === controller) {
          abortRef.current = null;
          setStreaming(false);
        }
      }
    },
    [invalidatePreviousPreviews, refreshCart, user.budget],
  );

  // Send starter prompt once when arriving via persona shortcut
  useEffect(() => {
    if (initialStarter && !starterSentRef.current) {
      starterSentRef.current = true;
      runStream({ userText: initialStarter });
    }
  }, [initialStarter, runStream]);

  const handleComposerSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = input.trim();
    if (!trimmed || streaming) return;
    setInput('');
    runStream({ userText: trimmed, restoreInputOnError: trimmed });
  };

  const handleQuickPrompt = (prompt: string) => {
    if (streaming) return;
    runStream({ userText: prompt });
  };

  const handleAddDish = async (dish: DishRecommendation) => {
    setAddingDishId(dish.dish_id);
    setCartPending(true);
    setGlobalError(null);
    try {
      const nextCart = await api.mutateCart(
        {
          action: 'add',
          dish_id: dish.dish_id,
          quantity: 1,
          expected_version: cart.version,
        },
        user.budget,
      );
      setCart(nextCart);
      setBudgetOffer(null);
      setBudgetRetryFn(null);
      invalidatePreviousPreviews(null);
      setActiveConfirmationId(null);
    } catch (err) {
      if (err instanceof ApiError && err.code === 'BUDGET_EXCEEDED') {
        const needed =
          typeof err.body?.details?.prospective_total === 'number'
            ? Math.ceil(err.body.details.prospective_total)
            : undefined;
        const cap =
          typeof err.body?.details?.cap === 'number'
            ? Math.floor(err.body.details.cap)
            : user.budget;
        setBudgetOffer({ needed, cap, retryLabel: 'add' });
        setBudgetRetryFn(() => async () => {
          await handleAddDish(dish);
        });
      }
      setGlobalError(err instanceof Error ? err.message : 'Could not add dish to cart.');
      await refreshCart(user.budget);
    } finally {
      setAddingDishId(null);
      setCartPending(false);
    }
  };

  const handleUpdateQuantity = async (item: CartItem, nextQuantity: number) => {
    setCartPending(true);
    setGlobalError(null);
    try {
      const nextCart =
        nextQuantity <= 0
          ? await api.mutateCart(
              { action: 'remove', dish_id: item.dish_id, expected_version: cart.version },
              user.budget,
            )
          : await api.mutateCart(
              {
                action: 'set_quantity',
                dish_id: item.dish_id,
                quantity: nextQuantity,
                expected_version: cart.version,
              },
              user.budget,
            );
      setCart(nextCart);
      setBudgetOffer(null);
      setBudgetRetryFn(null);
      invalidatePreviousPreviews(null);
      setActiveConfirmationId(null);
    } catch (err) {
      if (err instanceof ApiError && err.code === 'BUDGET_EXCEEDED') {
        const needed =
          typeof err.body?.details?.prospective_total === 'number'
            ? Math.ceil(err.body.details.prospective_total)
            : undefined;
        const cap =
          typeof err.body?.details?.cap === 'number'
            ? Math.floor(err.body.details.cap)
            : user.budget;
        setBudgetOffer({ needed, cap, retryLabel: 'update' });
        setBudgetRetryFn(() => async () => {
          await handleUpdateQuantity(item, nextQuantity);
        });
      }
      setGlobalError(err instanceof Error ? err.message : 'Could not update cart item.');
      await refreshCart(user.budget);
    } finally {
      setCartPending(false);
    }
  };

  const handleRemoveItem = async (item: CartItem) => {
    setCartPending(true);
    setGlobalError(null);
    try {
      const nextCart = await api.mutateCart(
        { action: 'remove', dish_id: item.dish_id, expected_version: cart.version },
        user.budget,
      );
      setCart(nextCart);
      invalidatePreviousPreviews(null);
      setActiveConfirmationId(null);
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : 'Could not remove item.');
      await refreshCart(user.budget);
    } finally {
      setCartPending(false);
    }
  };

  const handleClearCart = async () => {
    setCartPending(true);
    setGlobalError(null);
    try {
      const nextCart = await api.mutateCart(
        { action: 'clear', expected_version: cart.version },
        user.budget,
      );
      setCart(nextCart);
      invalidatePreviousPreviews(null);
      setActiveConfirmationId(null);
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : 'Could not clear cart.');
      await refreshCart(user.budget);
    } finally {
      setCartPending(false);
    }
  };

  const handleReviewOrder = async () => {
    setCartPending(true);
    setCartDrawerOpen(false);
    setGlobalError(null);
    try {
      const preview = await api.previewOrder({ expected_version: cart.version });
      invalidatePreviousPreviews(preview.confirmation_id);
      setActiveConfirmationId(preview.confirmation_id);
      setMessages((prev) => [
        ...prev,
        {
          id: makeId('assistant'),
          role: 'assistant',
          text:
            preview.total > 2000
              ? 'Please review your order below. Because the total is above ₹2,000, a second confirmation will follow.'
              : 'Please review your itemized order preview below before approving.',
          timestamp: new Date().toISOString(),
          preview,
        },
      ]);
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : 'Could not create order preview.');
      await refreshCart(user.budget);
    } finally {
      setCartPending(false);
    }
  };

  const handleApprovePreview = async (confirmationId: string) => {
    setCartPending(true);
    setGlobalError(null);
    try {
      const result = await api.placeOrder(confirmationId);
      if (result.kind === 'second_confirmation') {
        const nextPreview: OrderPreview = result.preview;
        invalidatePreviousPreviews(nextPreview.confirmation_id);
        setActiveConfirmationId(nextPreview.confirmation_id);
        setMessages((prev) => [
          ...prev,
          {
            id: makeId('assistant'),
            role: 'assistant',
            text: `Second approval required for ${formatRupees(nextPreview.total)}. Confirm again below to place the order.`,
            timestamp: new Date().toISOString(),
            preview: nextPreview,
          },
        ]);
      } else {
        const order: OrderStatusPayload = result.order;
        invalidatePreviousPreviews(null);
        setActiveConfirmationId(null);
        setCart(emptyCart(user.budget));
        setMessages((prev) => [
          ...prev,
          {
            id: makeId('assistant'),
            role: 'assistant',
            text: `Order confirmed! Tracking status for ${order.order_id.slice(0, 8)} below.`,
            timestamp: new Date().toISOString(),
            order,
          },
        ]);
      }
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : 'Order approval failed.');
      await refreshCart(user.budget);
    } finally {
      setCartPending(false);
    }
  };

  const handleCancelPreview = (confirmationId: string) => {
    invalidatePreviousPreviews(null);
    setActiveConfirmationId(null);
    setMessages((prev) => [
      ...prev,
      {
        id: makeId('assistant'),
        role: 'assistant',
        text: 'Preview cancelled. No order was placed — your cart is unchanged.',
        timestamp: new Date().toISOString(),
      },
    ]);
    // Notify server agent state when idle so pending preview is invalidated server-side too
    if (!streaming && confirmationId) {
      streamChat({
        action: { type: 'reject', confirmation_id: confirmationId },
        conversationId: conversationIdRef.current,
        onEvent: () => {},
      }).catch(() => {});
    }
  };

  const handleOrderUpdate = useCallback((updated: OrderStatusPayload) => {
    setMessages((prev) =>
      prev.map((m) => (m.order?.order_id === updated.order_id ? { ...m, order: updated } : m)),
    );
  }, []);

  const handleSaveProfile = async (patch: ProfilePatchPayload) => {
    const updated = await api.updateProfile(patch);
    setUser(updated);
    onUserUpdated(updated);
    setBudgetOffer(null);
    setBudgetRetryFn(null);
    invalidatePreviousPreviews(null);
    setActiveConfirmationId(null);
    await refreshCart(updated.budget);
  };

  const handleRaiseBudget = async (newBudget: number) => {
    setCartPending(true);
    setGlobalError(null);
    const retry = budgetRetryFn;
    try {
      const updated = await api.updateProfile({ budget: newBudget });
      setUser(updated);
      onUserUpdated(updated);
      setBudgetOffer(null);
      setBudgetRetryFn(null);
      invalidatePreviousPreviews(null);
      setActiveConfirmationId(null);
      await refreshCart(updated.budget);
      if (retry) {
        await retry();
      } else {
        setMessages((prev) => [
          ...prev,
          {
            id: makeId('assistant'),
            role: 'assistant',
            text: `Budget updated to ${formatRupees(updated.budget)}. You can go ahead and add your item now.`,
            timestamp: new Date().toISOString(),
          },
        ]);
      }
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : 'Could not update budget.');
    } finally {
      setCartPending(false);
    }
  };

  const handleLogoutClick = async () => {
    setLoggingOut(true);
    abortRef.current?.abort();
    try {
      await api.logout();
    } catch {
      // Clear local session regardless
    } finally {
      setLoggingOut(false);
      onLogout();
    }
  };

  const itemCount = cart.items.reduce((sum, i) => sum + i.quantity, 0);

  return (
    <div className="flex min-h-screen flex-col bg-canvas">
      <a href="#chat-composer" className="sr-only sr-only-focusable">
        Skip to message composer
      </a>

      {/* Top Header */}
      <header className="sticky top-0 z-30 border-b border-line bg-surface/95 backdrop-blur">
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-2 px-3 py-2.5 sm:px-5">
          <div className="flex min-w-0 items-center gap-2.5">
            <span
              aria-hidden="true"
              className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-brand-600 text-white"
            >
              <Sparkles className="h-4 w-4" />
            </span>
            <div className="min-w-0">
              <p className="truncate text-sm font-bold text-ink">Twiggy Genie</p>
              <p className="flex items-center gap-1 truncate text-[11px] text-ink-muted">
                <MapPin className="h-3 w-3 shrink-0" aria-hidden="true" />
                <span className="truncate">{user.city}</span>
                {user.location_is_estimated && (
                  <span
                    data-testid="location-estimated-badge"
                    className="shrink-0 rounded bg-amber-100 px-1.5 py-0.2 text-[10px] font-semibold text-amber-900"
                  >
                    Estimated
                  </span>
                )}
              </p>
            </div>
          </div>

          <div
            className="order-3 flex w-full flex-wrap items-center gap-1.5 text-[11px] font-medium sm:order-2 sm:w-auto"
            aria-label="Active preferences"
          >
            <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-emerald-900">
              {dietLabel(user.diet)}
            </span>
            <span className="rounded-full border border-line bg-canvas px-2.5 py-0.5 text-ink">
              {user.allergens.length > 0
                ? `No ${user.allergens.map(allergenLabel).join(', ')}`
                : 'No allergens'}
            </span>
            <span className="rounded-full border border-brand-100 bg-brand-50 px-2.5 py-0.5 tabular-nums text-brand-700">
              {formatRupees(user.budget)} budget
            </span>
          </div>

          <div className="order-2 flex items-center gap-1.5 sm:order-3">
            <button
              type="button"
              onClick={() => setProfileOpen(true)}
              data-testid="open-profile-btn"
              className="inline-flex items-center gap-1.5 rounded-xl border border-line bg-surface px-2.5 py-1.5 text-xs font-medium text-ink hover:border-brand-500"
            >
              <Settings2 className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Profile</span>
            </button>
            <button
              type="button"
              onClick={handleLogoutClick}
              disabled={loggingOut}
              data-testid="logout-btn"
              className="inline-flex items-center gap-1.5 rounded-xl border border-line bg-surface px-2.5 py-1.5 text-xs font-medium text-ink hover:border-red-400 hover:text-red-800 disabled:opacity-50"
            >
              <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
              <span className="hidden sm:inline">Log out</span>
            </button>
          </div>
        </div>
      </header>

      {/* Main Layout: ~70% chat / ~30% cart sidebar on desktop */}
      <div className="mx-auto flex w-full max-w-[1440px] flex-1 min-h-0">
        <main className="flex min-w-0 flex-1 flex-col lg:w-[70%]">
          <div className="nice-scroll flex-1 overflow-y-auto px-3 pb-36 pt-4 sm:px-6 lg:pb-8">
            <div className="mx-auto max-w-3xl space-y-5">
              {/* Starter prompt area */}
              <section aria-labelledby="craving-heading" className="rounded-3xl border border-line bg-surface p-4 shadow-card sm:p-5">
                <h1 id="craving-heading" className="text-xl font-bold text-ink sm:text-2xl">
                  What are you craving today?
                </h1>
                <p className="mt-1 text-xs text-ink-muted sm:text-sm">
                  Signed in as <span className="font-semibold text-ink">{user.name}</span>. Ask naturally or pick a shortcut below.
                </p>

                <div className="mt-3.5 flex flex-wrap gap-2" role="group" aria-label="Quick meal ideas">
                  {STARTER_CHIPS.map((chip) => (
                    <button
                      key={chip.label}
                      type="button"
                      disabled={streaming}
                      onClick={() => handleQuickPrompt(chip.prompt)}
                      className="rounded-full border border-brand-100 bg-brand-50 px-3.5 py-1.5 text-xs font-semibold text-brand-700 transition hover:border-brand-500 hover:bg-brand-100 disabled:opacity-50"
                    >
                      {chip.label}
                    </button>
                  ))}
                </div>

                <div className="mt-3 flex flex-wrap gap-1.5" role="group" aria-label="Browse by cuisine">
                  {CUISINES.map((cuisine) => (
                    <button
                      key={cuisine}
                      type="button"
                      disabled={streaming}
                      onClick={() => handleQuickPrompt(`Show me ${cuisine} options`)}
                      className="rounded-full border border-line bg-canvas px-3 py-1 text-[11px] font-medium text-ink-muted transition hover:border-ink-subtle hover:text-ink disabled:opacity-50"
                    >
                      {cuisine}
                    </button>
                  ))}
                </div>
              </section>

              {/* Messages */}
              <div
                className="space-y-4"
                role="log"
                aria-live="polite"
                aria-label="Conversation with Twiggy Genie"
              >
                {messages.map((msg) => (
                  <div
                    key={msg.id}
                    className={`flex flex-col ${
                      msg.role === 'user' ? 'items-end' : 'items-start'
                    }`}
                  >
                    {msg.role === 'user' ? (
                      <div className="max-w-[88%] rounded-2xl rounded-br-sm bg-ink px-4 py-2.5 text-sm text-white shadow-sm sm:max-w-[75%]">
                        {msg.text}
                      </div>
                    ) : (
                      <div className="w-full max-w-full">
                        {msg.traces && msg.traces.length > 0 && <ToolTrace traces={msg.traces} />}
                        {(msg.text || (streaming && !msg.recommendations && !msg.preview && !msg.order)) && (
                          <div
                            className={`inline-block max-w-[95%] break-words rounded-2xl rounded-bl-sm border px-4 py-2.5 text-sm leading-relaxed shadow-card sm:max-w-[92%] ${
                              msg.error
                                ? 'border-red-300 bg-red-50 text-red-900'
                                : 'border-line bg-surface text-ink'
                            }`}
                          >
                            {msg.text ? (
                              <InlineMarkdown text={msg.text} />
                            ) : (
                              <span className="inline-flex items-center gap-2 text-ink-muted">
                                <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                                Checking menus and safety rules…
                              </span>
                            )}
                          </div>
                        )}

                        {msg.recommendations && msg.recommendations.length > 0 && (
                          <DishGrid
                            dishes={msg.recommendations}
                            onAdd={handleAddDish}
                            disabled={cartPending || streaming}
                            addingDishId={addingDishId}
                          />
                        )}

                        {msg.showQuickReplies && (
                          <QuickReplies onSelect={handleQuickPrompt} disabled={streaming} />
                        )}

                        {msg.preview && (
                          <Preview
                            preview={msg.preview}
                            isStale={activeConfirmationId !== msg.preview.confirmation_id}
                            pending={cartPending}
                            onApprove={handleApprovePreview}
                            onCancel={handleCancelPreview}
                          />
                        )}

                        {msg.order && (
                          <OrderTracker
                            initialOrder={msg.order}
                            onOrderUpdate={handleOrderUpdate}
                          />
                        )}
                      </div>
                    )}
                  </div>
                ))}
                <div ref={endRef} />
              </div>

              {budgetOffer && (
                <BudgetRaiseBanner
                  offer={budgetOffer}
                  pending={cartPending}
                  onRaise={handleRaiseBudget}
                  onDismiss={() => {
                    setBudgetOffer(null);
                    setBudgetRetryFn(null);
                  }}
                />
              )}

              {globalError && (
                <div
                  role="alert"
                  className="flex items-start justify-between gap-2 rounded-2xl border border-red-300 bg-red-50 px-4 py-3 text-xs text-red-900"
                >
                  <span className="flex items-start gap-2">
                    <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                    <span>{globalError}</span>
                  </span>
                  <button
                    type="button"
                    aria-label="Dismiss error"
                    onClick={() => setGlobalError(null)}
                    className="rounded p-0.5 hover:bg-red-100"
                  >
                    <X className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                </div>
              )}
            </div>
          </div>

          {/* Sticky Composer */}
          <div className="sticky bottom-14 z-20 border-t border-line bg-surface/95 px-3 py-3 backdrop-blur sm:px-6 lg:bottom-0">
            <form
              onSubmit={handleComposerSubmit}
              className="mx-auto flex max-w-3xl items-end gap-2"
            >
              <div className="flex-1 min-w-0">
                <label htmlFor="chat-composer" className="sr-only">
                  Message Twiggy Genie
                </label>
                <input
                  id="chat-composer"
                  type="text"
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  onFocus={() => setInputFocused(true)}
                  onBlur={() => setInputFocused(false)}
                  placeholder={!inputFocused && !input ? activePlaceholder : ''}
                  aria-label="Message Twiggy Genie"
                  className="w-full rounded-2xl border border-line bg-canvas px-4 py-3 text-sm text-ink placeholder:text-ink-subtle focus:bg-surface"
                />
              </div>
              {streaming ? (
                <button
                  type="button"
                  onClick={() => abortRef.current?.abort()}
                  aria-label="Stop response"
                  className="inline-flex h-[46px] shrink-0 items-center gap-1.5 rounded-2xl bg-ink px-4 text-sm font-semibold text-white hover:bg-ink/90"
                >
                  <Square className="h-3.5 w-3.5 fill-current" aria-hidden="true" />
                  <span className="hidden sm:inline">Stop</span>
                </button>
              ) : (
                <button
                  type="submit"
                  disabled={!input.trim()}
                  data-testid="send-chat-btn"
                  aria-label="Send message"
                  className="inline-flex h-[46px] shrink-0 items-center gap-1.5 rounded-2xl bg-brand-600 px-4 text-sm font-semibold text-white transition hover:bg-brand-700 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  <Send className="h-4 w-4" aria-hidden="true" />
                  <span className="hidden sm:inline">Send</span>
                </button>
              )}
            </form>
          </div>
        </main>

        {/* Desktop Cart Sidebar (~30% width) */}
        <aside
          className="hidden w-[30%] min-w-[310px] max-w-[420px] border-l border-line bg-surface lg:sticky lg:top-[57px] lg:flex lg:h-[calc(100vh-57px)] lg:flex-col"
          aria-label="Cart sidebar"
        >
          <Cart
            cart={cart}
            pending={cartPending}
            onUpdateQuantity={handleUpdateQuantity}
            onRemove={handleRemoveItem}
            onClear={handleClearCart}
            onReviewOrder={handleReviewOrder}
          />
        </aside>
      </div>

      {/* Mobile Sticky Bottom Cart Button */}
      <div className="fixed inset-x-0 bottom-0 z-30 border-t border-line bg-surface px-3 py-2 lg:hidden">
        <button
          type="button"
          onClick={() => setCartDrawerOpen(true)}
          data-testid="mobile-view-cart-btn"
          className="flex w-full items-center justify-between rounded-2xl bg-brand-600 px-4 py-2.5 text-sm font-semibold text-white shadow-elevated hover:bg-brand-700"
        >
          <span className="inline-flex items-center gap-2">
            <ShoppingBag className="h-4 w-4" aria-hidden="true" />
            View cart · {formatRupees(cart.total)}
          </span>
          <span className="rounded-full bg-white/20 px-2 py-0.5 text-xs tabular-nums">
            {itemCount} {itemCount === 1 ? 'item' : 'items'}
          </span>
        </button>
      </div>

      {/* Mobile Cart Drawer */}
      {cartDrawerOpen && (
        <div
          className="fixed inset-0 z-50 flex items-end bg-ink/40 backdrop-blur-[1px] lg:hidden"
          role="dialog"
          aria-modal="true"
          aria-label="Cart drawer"
        >
          <div className="flex max-h-[88vh] w-full flex-col overflow-hidden rounded-t-3xl bg-surface shadow-elevated">
            <div className="flex items-center justify-between border-b border-line px-4 py-3">
              <span className="text-sm font-semibold text-ink">Cart summary</span>
              <button
                type="button"
                onClick={() => setCartDrawerOpen(false)}
                aria-label="Close cart drawer"
                className="rounded-lg p-1.5 text-ink-muted hover:bg-canvas hover:text-ink"
              >
                <X className="h-5 w-5" aria-hidden="true" />
              </button>
            </div>
            <div className="min-h-0 flex-1 overflow-y-auto">
              <Cart
                cart={cart}
                pending={cartPending}
                onUpdateQuantity={handleUpdateQuantity}
                onRemove={handleRemoveItem}
                onClear={handleClearCart}
                onReviewOrder={handleReviewOrder}
              />
            </div>
          </div>
        </div>
      )}

      {/* Profile Modal / Drawer */}
      <Profile
        profile={user}
        open={profileOpen}
        onClose={() => setProfileOpen(false)}
        onSave={handleSaveProfile}
        hasActiveCartOrPreview={cart.items.length > 0 || activeConfirmationId !== null}
      />
    </div>
  );
};
