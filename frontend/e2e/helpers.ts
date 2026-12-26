import type { Page } from '@playwright/test';

export interface MockSessionState {
  user: {
    id: string;
    kind: string;
    name: string;
    email?: string | null;
    city: string;
    address: string;
    lat: number;
    lng: number;
    location_is_estimated: boolean;
    diet: string;
    allergens: string[];
    budget: number;
    profile_version: number;
  } | null;
  cart: {
    restaurant_id: string | null;
    restaurant_name: string | null;
    restaurant_is_open: boolean;
    items: {
      dish_id: string;
      name: string;
      unit_price: number;
      quantity: number;
      line_total: number;
      eligible: boolean;
    }[];
    version: number;
    total: number;
    budget: number;
    effective_cap: number;
    remaining_budget: number;
    eta_minutes: number | null;
    invalid_items: { dish_id: string; name: string; code: string; message: string }[];
  };
  previews: Map<string, { confirmation_id: string; stage: 1 | 2; total: number; invalidated: boolean }>;
  orders: Map<string, { order_id: string; status: string; total: number; placed_at: string; cancellable: boolean; restaurant_name: string }>;
  failNextChat?: boolean;
  highValueNext?: boolean;
}

export const SAMPLE_RECOMMENDATIONS = [
  {
    restaurant: { id: 'R001', name: 'Chaat Hub 1', city: 'Bengaluru', cuisine: 'South Indian', rating: 4.6, is_open: true },
    matching_dish: {
      id: 'D0001',
      restaurant_id: 'R001',
      name: 'Mysore Masala Dosa',
      veg_type: 'veg',
      jain_friendly: false,
      spice_level: 4,
      allergens: [],
      price: 343,
      rating: 4.6,
      eta_minutes: 18,
    },
    eta_minutes: 18,
  },
  {
    restaurant: { id: 'R002', name: 'Spice Garden', city: 'Bengaluru', cuisine: 'North Indian', rating: 4.4, is_open: true },
    matching_dish: {
      id: 'D0011',
      restaurant_id: 'R002',
      name: 'Paneer Tikka Roll',
      veg_type: 'veg',
      jain_friendly: false,
      spice_level: 3,
      allergens: ['dairy', 'gluten'],
      price: 260,
      rating: 4.4,
      eta_minutes: 22,
    },
    eta_minutes: 22,
  },
  {
    restaurant: { id: 'R003', name: 'Dosa Corner', city: 'Bengaluru', cuisine: 'South Indian', rating: 4.3, is_open: true },
    matching_dish: {
      id: 'D0021',
      restaurant_id: 'R003',
      name: 'Ghee Roast Dosa',
      veg_type: 'veg',
      jain_friendly: true,
      spice_level: 2,
      allergens: ['dairy'],
      price: 220,
      rating: 4.3,
      eta_minutes: 20,
    },
    eta_minutes: 20,
  },
  {
    restaurant: { id: 'R004', name: 'Curry Express', city: 'Bengaluru', cuisine: 'South Indian', rating: 4.1, is_open: true },
    matching_dish: {
      id: 'D0031',
      restaurant_id: 'R004',
      name: 'Pepper Rasam Bowl',
      veg_type: 'veg',
      jain_friendly: true,
      spice_level: 4,
      allergens: [],
      price: 180,
      rating: 4.1,
      eta_minutes: 16,
    },
    eta_minutes: 16,
  },
];

function sseFrame(id: string, event: string, data: Record<string, unknown>): string {
  return `id: ${id}\nevent: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
}

export function createMockState(initialUser: MockSessionState['user'] = null): MockSessionState {
  const budget = initialUser?.budget ?? 500;
  return {
    user: initialUser,
    cart: {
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
      invalid_items: [],
    },
    previews: new Map(),
    orders: new Map(),
  };
}

function recalcCart(state: MockSessionState) {
  const total = state.cart.items.reduce((s, i) => s + i.line_total, 0);
  const budget = state.user?.budget ?? 500;
  state.cart.total = total;
  state.cart.budget = budget;
  state.cart.effective_cap = budget;
  state.cart.remaining_budget = budget - total;
}

export async function installMockBackend(page: Page, state: MockSessionState): Promise<void> {
  let idCounter = 1;

  await page.route('**/api/**', async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname;
    const method = req.method();

    if (path === '/api/profile' && method === 'GET') {
      if (!state.user) {
        return route.fulfill({ status: 401, contentType: 'application/json', body: JSON.stringify({ code: 'UNAUTHORIZED', message: 'Not authenticated' }) });
      }
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(state.user) });
    }

    if (path === '/api/profile' && method === 'PATCH') {
      if (!state.user) return route.fulfill({ status: 401, body: '{}' });
      const body = req.postDataJSON() as Record<string, unknown>;
      state.user = {
        ...state.user,
        ...body,
        profile_version: state.user.profile_version + 1,
      };
      recalcCart(state);
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(state.user) });
    }

    if (path === '/api/auth/guest' && method === 'POST') {
      const body = (req.postDataJSON() || {}) as Record<string, unknown>;
      const persona = body.persona as string | undefined;
      const uid = `user-${idCounter++}-${Math.random().toString(36).slice(2, 6)}`;
      if (persona === 'ananya') {
        state.user = {
          id: uid,
          kind: 'persona',
          name: 'Ananya',
          city: 'Bengaluru',
          address: 'Bengaluru (Estimated city centre)',
          lat: 12.9716,
          lng: 77.5946,
          location_is_estimated: true,
          diet: 'veg',
          allergens: ['peanut'],
          budget: 300,
          profile_version: 1,
        };
        recalcCart(state);
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ user: state.user, csrf_token: `csrf-${uid}`, starter_message: 'Something spicy under ₹300' }),
        });
      }
      if (persona === 'rahul') {
        state.user = {
          id: uid,
          kind: 'persona',
          name: 'Rahul',
          city: 'Chennai',
          address: 'Chennai (Estimated city centre)',
          lat: 13.0827,
          lng: 80.2707,
          location_is_estimated: true,
          diet: 'nonveg',
          allergens: ['shellfish'],
          budget: 500,
          profile_version: 1,
        };
        recalcCart(state);
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ user: state.user, csrf_token: `csrf-${uid}`, starter_message: 'I want prawn curry' }),
        });
      }
      if (persona === 'priya') {
        state.user = {
          id: uid,
          kind: 'persona',
          name: 'Priya',
          city: 'Mumbai',
          address: 'Mumbai (Estimated city centre)',
          lat: 19.076,
          lng: 72.8777,
          location_is_estimated: true,
          diet: 'jain',
          allergens: ['gluten'],
          budget: 400,
          profile_version: 1,
        };
        recalcCart(state);
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ user: state.user, csrf_token: `csrf-${uid}`, starter_message: 'Find me a Jain lunch' }),
        });
      }
      state.user = {
        id: uid,
        kind: 'guest',
        name: String(body.name || 'Guest'),
        city: String(body.city || 'Bengaluru'),
        address: String(body.address || `${body.city || 'Bengaluru'} (Estimated city centre)`),
        lat: Number(body.lat ?? 12.9716),
        lng: Number(body.lng ?? 77.5946),
        location_is_estimated: !(body.lat && body.lng),
        diet: String(body.diet || 'veg'),
        allergens: Array.isArray(body.allergens) ? (body.allergens as string[]) : [],
        budget: Number(body.budget || 500),
        profile_version: 1,
      };
      recalcCart(state);
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ user: state.user, csrf_token: `csrf-${uid}` }),
      });
    }

    if (path === '/api/auth/logout' && method === 'POST') {
      state.user = null;
      state.cart.items = [];
      state.cart.restaurant_id = null;
      state.cart.restaurant_name = null;
      recalcCart(state);
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true }) });
    }

    if (path === '/api/cart' && method === 'GET') {
      recalcCart(state);
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(state.cart) });
    }

    if (path === '/api/cart/items' && method === 'POST') {
      const body = (req.postDataJSON() || {}) as Record<string, unknown>;
      const action = String(body.action || 'add');
      const dishId = String(body.dish_id || '');
      if (action === 'clear') {
        state.cart.items = [];
        state.cart.restaurant_id = null;
        state.cart.restaurant_name = null;
      } else if (action === 'remove') {
        state.cart.items = state.cart.items.filter((i) => i.dish_id !== dishId);
        if (state.cart.items.length === 0) {
          state.cart.restaurant_id = null;
          state.cart.restaurant_name = null;
        }
      } else if (action === 'set_quantity') {
        const qty = Number(body.quantity || 1);
        state.cart.items = state.cart.items.map((i) =>
          i.dish_id === dishId ? { ...i, quantity: qty, line_total: i.unit_price * qty } : i,
        );
      } else if (action === 'add') {
        const match = SAMPLE_RECOMMENDATIONS.find((r) => r.matching_dish.id === dishId);
        const unitPrice = match?.matching_dish.price ?? 343;
        const name = match?.matching_dish.name ?? 'Mysore Masala Dosa';
        state.cart.restaurant_id = match?.restaurant.id ?? 'R001';
        state.cart.restaurant_name = match?.restaurant.name ?? 'Chaat Hub 1';
        const existing = state.cart.items.find((i) => i.dish_id === dishId);
        if (existing) {
          existing.quantity += 1;
          existing.line_total = existing.quantity * existing.unit_price;
        } else {
          state.cart.items.push({
            dish_id: dishId,
            name,
            unit_price: unitPrice,
            quantity: 1,
            line_total: unitPrice,
            eligible: true,
          });
        }
      }
      state.cart.version += 1;
      state.cart.eta_minutes = 18;
      recalcCart(state);
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(state.cart) });
    }

    if (path === '/api/orders/preview' && method === 'POST') {
      const confId = `conf-stage1-${idCounter++}`;
      const total = state.highValueNext ? 2058 : state.cart.total;
      const preview = {
        confirmation_id: confId,
        stage: 1 as const,
        expires_at: new Date(Date.now() + 300_000).toISOString(),
        total,
        eta_minutes: 18,
        requires_second_confirmation: total > 2000,
        snapshot: {
          restaurant_id: state.cart.restaurant_id || 'R001',
          restaurant_name: state.cart.restaurant_name || 'Chaat Hub 1',
          items: state.cart.items.map((i) => ({ ...i })),
          total_amount: total,
          eta_minutes: 18,
          delivery_city: state.user?.city || 'Bengaluru',
          delivery_address: state.user?.address || 'Bengaluru (Estimated city centre)',
          location_is_estimated: state.user?.location_is_estimated ?? true,
        },
      };
      state.previews.set(confId, { confirmation_id: confId, stage: 1, total, invalidated: false });
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(preview) });
    }

    if (path === '/api/orders' && method === 'POST') {
      const body = (req.postDataJSON() || {}) as Record<string, unknown>;
      const confId = String(body.confirmation_id || '');
      const prev = state.previews.get(confId);
      if (!prev) {
        return route.fulfill({ status: 400, contentType: 'application/json', body: JSON.stringify({ code: 'INVALID_CONFIRMATION', message: 'Confirmation invalid or expired.' }) });
      }
      if (prev.stage === 1 && prev.total > 2000) {
        const conf2 = `conf-stage2-${idCounter++}`;
        state.previews.set(conf2, { confirmation_id: conf2, stage: 2, total: prev.total, invalidated: false });
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            ok: false,
            code: 'SECOND_CONFIRMATION_REQUIRED',
            requires_second_confirmation: true,
            stage: 2,
            confirmation_id: conf2,
            expires_at: new Date(Date.now() + 300_000).toISOString(),
            total: prev.total,
            eta_minutes: 18,
            snapshot: {
              restaurant_id: state.cart.restaurant_id || 'R001',
              restaurant_name: state.cart.restaurant_name || 'Chaat Hub 1',
              items: state.cart.items.map((i) => ({ ...i })),
              total_amount: prev.total,
              eta_minutes: 18,
              delivery_city: state.user?.city || 'Bengaluru',
              delivery_address: state.user?.address || 'Bengaluru (Estimated city centre)',
              location_is_estimated: true,
            },
          }),
        });
      }
      const orderId = `ord-${idCounter++}-abcd`;
      const order = {
        order_id: orderId,
        status: 'PLACED',
        total: prev.total,
        eta_minutes: 18,
        placed_at: new Date().toISOString(),
        cancellable: true,
        restaurant_name: state.cart.restaurant_name || 'Chaat Hub 1',
      };
      state.orders.set(orderId, order);
      state.cart.items = [];
      state.cart.restaurant_id = null;
      state.cart.restaurant_name = null;
      recalcCart(state);
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(order) });
    }

    if (path.startsWith('/api/orders/') && path.endsWith('/cancel') && method === 'POST') {
      const orderId = path.split('/')[3];
      const existing = state.orders.get(orderId);
      if (!existing) return route.fulfill({ status: 404, body: '{}' });
      existing.status = 'CANCELLED';
      existing.cancellable = false;
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(existing) });
    }

    if (path.startsWith('/api/orders/') && method === 'GET') {
      const orderId = path.split('/')[3];
      const existing = state.orders.get(orderId);
      if (!existing) return route.fulfill({ status: 404, body: '{}' });
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(existing) });
    }

    if (path === '/api/chat/stream' && method === 'POST') {
      if (state.failNextChat) {
        state.failNextChat = false;
        return route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ message: 'Temporary connection issue' }) });
      }
      const body = (req.postDataJSON() || {}) as Record<string, unknown>;
      const msg = String(body.message || '').toLowerCase();

      if (msg.includes('prawn')) {
        const sse =
          sseFrame('e1', 'tool_start', { call_id: 't1', tool_name: 'search_restaurants' }) +
          sseFrame('e2', 'tool_end', { call_id: 't1', tool_name: 'search_restaurants', ok: false, code: 'ALLERGEN_CONFLICT', duration_ms: 42, summary: 'Excluded shellfish items per your profile' }) +
          sseFrame('e3', 'text_delta', { text: 'I cannot recommend prawn curry because shellfish is excluded in your profile. Would you like a non-shellfish alternative?' }) +
          sseFrame('e4', 'done', { ok: true });
        return route.fulfill({
          status: 200,
          headers: { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache' },
          body: sse,
        });
      }

      const sse =
        sseFrame('e1', 'tool_start', { call_id: 't1', tool_name: 'search_restaurants' }) +
        sseFrame('e2', 'tool_end', { call_id: 't1', tool_name: 'search_restaurants', ok: true, duration_ms: 88, summary: 'Found 4 matching eligible options' }) +
        sseFrame('e3', 'text_delta', { text: 'Here are top matching options for you:' }) +
        sseFrame('e4', 'recommendations', { results: SAMPLE_RECOMMENDATIONS }) +
        sseFrame('e5', 'done', { ok: true });
      return route.fulfill({
        status: 200,
        headers: { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache' },
        body: sse,
      });
    }

    return route.fulfill({ status: 404, contentType: 'application/json', body: JSON.stringify({ code: 'NOT_FOUND', message: 'Route not mocked' }) });
  });
}
