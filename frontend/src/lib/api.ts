import type {
  ApiErrorBody,
  AuthResponse,
  CartMutationPayload,
  CartState,
  DishRecommendation,
  GuestPayload,
  LoginPayload,
  OrderPreview,
  OrderStatusPayload,
  ProfilePatchPayload,
  RestaurantSummary,
  SignupPayload,
  UserProfile,
} from './types';

let inMemoryCsrfToken: string | null = null;

export function setCsrfToken(token: string | null | undefined): void {
  if (token) {
    inMemoryCsrfToken = token;
  } else if (token === null) {
    inMemoryCsrfToken = null;
  }
}

export function getCsrfToken(): string | null {
  if (inMemoryCsrfToken) return inMemoryCsrfToken;
  if (typeof document === 'undefined') return null;
  const cookieNames = ['csrf_token', 'twiggy_csrf', 'csrftoken'];
  const pairs = document.cookie ? document.cookie.split(';') : [];
  for (const raw of pairs) {
    const idx = raw.indexOf('=');
    if (idx === -1) continue;
    const key = raw.slice(0, idx).trim();
    const val = raw.slice(idx + 1).trim();
    if (cookieNames.includes(key) && val) {
      return decodeURIComponent(val);
    }
  }
  return null;
}

export class ApiError extends Error {
  status: number;
  code: string;
  body?: ApiErrorBody;

  constructor(status: number, code: string, message: string, body?: ApiErrorBody) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.body = body;
  }
}

function extractErrorMessage(status: number, body: ApiErrorBody | null): { code: string; message: string } {
  if (!body) {
    return {
      code: `HTTP_${status}`,
      message: status === 401 ? 'Please sign in again.' : 'Something went wrong. Please try again.',
    };
  }
  const code = body.code || `HTTP_${status}`;
  if (typeof body.message === 'string' && body.message.trim()) {
    return { code, message: body.message };
  }
  if (typeof body.detail === 'string' && body.detail.trim()) {
    return { code, message: body.detail };
  }
  if (Array.isArray(body.detail) && body.detail.length > 0) {
    const first = body.detail.map((d) => d?.msg).filter(Boolean).join('; ');
    if (first) return { code, message: first };
  }
  return { code, message: `Request failed (${status}).` };
}

export function buildAuthHeaders(isMutation: boolean, extra?: HeadersInit): Headers {
  const headers = new Headers(extra);
  if (!headers.has('Accept')) {
    headers.set('Accept', 'application/json');
  }
  if (isMutation) {
    const csrf = getCsrfToken();
    if (csrf && !headers.has('X-CSRF-Token')) {
      headers.set('X-CSRF-Token', csrf);
    }
  }
  return headers;
}

async function request<T>(
  path: string,
  options: RequestInit & { json?: unknown } = {},
): Promise<T> {
  const method = (options.method || 'GET').toUpperCase();
  const isMutation = !['GET', 'HEAD', 'OPTIONS'].includes(method);
  const headers = buildAuthHeaders(isMutation, options.headers);

  let body = options.body;
  if (options.json !== undefined) {
    headers.set('Content-Type', 'application/json');
    body = JSON.stringify(options.json);
  }

  const res = await fetch(path, {
    ...options,
    method,
    headers,
    body,
    credentials: 'include',
  });

  const headerCsrf = res.headers.get('X-CSRF-Token') || res.headers.get('x-csrf-token');
  if (headerCsrf) setCsrfToken(headerCsrf);

  const contentType = res.headers.get('content-type') || '';
  const isJson = contentType.includes('application/json');
  const parsed = isJson ? ((await res.json()) as Record<string, unknown>) : null;

  if (!res.ok) {
    const errBody = parsed as ApiErrorBody | null;
    const { code, message } = extractErrorMessage(res.status, errBody);
    throw new ApiError(res.status, code, message, errBody ?? undefined);
  }

  if (parsed && typeof parsed.csrf_token === 'string') {
    setCsrfToken(parsed.csrf_token);
  }

  return parsed as T;
}

export function normalizeProfile(raw: Record<string, unknown>): UserProfile {
  const source = (raw.user && typeof raw.user === 'object' ? raw.user : raw) as Record<string, unknown>;
  const csrf = typeof raw.csrf_token === 'string' ? raw.csrf_token : typeof source.csrf_token === 'string' ? source.csrf_token : null;
  if (csrf) setCsrfToken(csrf);

  return {
    id: String(source.id ?? source.user_id ?? ''),
    kind: source.kind as UserProfile['kind'],
    name: String(source.name ?? 'Guest'),
    email: typeof source.email === 'string' ? source.email : null,
    city: (source.city as UserProfile['city']) ?? 'Bengaluru',
    address: typeof source.address === 'string' ? source.address : null,
    lat: Number(source.lat ?? 12.9716),
    lng: Number(source.lng ?? 77.5946),
    location_is_estimated: Boolean(source.location_is_estimated ?? true),
    diet: (source.diet as UserProfile['diet']) ?? 'veg',
    allergens: Array.isArray(source.allergens)
      ? (source.allergens.map(String) as UserProfile['allergens'])
      : [],
    budget: Number(source.budget ?? 500),
    profile_version: typeof source.profile_version === 'number' ? source.profile_version : undefined,
    suggested_message: typeof source.suggested_message === 'string' ? source.suggested_message : null,
    csrf_token: csrf,
  };
}

export function normalizeCart(raw: Record<string, unknown> | null | undefined, fallbackBudget = 500): CartState {
  const data = (raw && typeof raw === 'object' ? (raw.cart && typeof raw.cart === 'object' ? raw.cart : raw) : {}) as Record<string, unknown>;
  const itemsRaw = Array.isArray(data.items) ? data.items : [];
  const items = itemsRaw.map((item) => {
    const it = item as Record<string, unknown>;
    const unitPrice = Number(it.unit_price ?? it.price ?? 0);
    const quantity = Number(it.quantity ?? 1);
    const lineTotal = Number(it.line_total ?? unitPrice * quantity);
    return {
      dish_id: String(it.dish_id ?? it.id ?? ''),
      dish_name: String(it.dish_name ?? it.name ?? 'Dish'),
      veg_type: it.veg_type as DishRecommendation['veg_type'] | undefined,
      jain_friendly: typeof it.jain_friendly === 'boolean' ? it.jain_friendly : undefined,
      spice_level: typeof it.spice_level === 'number' ? it.spice_level : undefined,
      allergens: Array.isArray(it.allergens) ? it.allergens.map(String) : undefined,
      unit_price: unitPrice,
      quantity,
      line_total: lineTotal,
      prep_minutes: typeof it.prep_minutes === 'number' ? it.prep_minutes : undefined,
      eligible: typeof it.eligible === 'boolean' ? it.eligible : true,
      invalid_reason: typeof (it.invalid_reason ?? it.ineligible_reason) === 'string'
        ? String(it.invalid_reason ?? it.ineligible_reason)
        : null,
      invalid_code: typeof (it.invalid_code ?? it.ineligible_code) === 'string'
        ? String(it.invalid_code ?? it.ineligible_code)
        : null,
    };
  });

  const total = Number(data.total ?? data.total_amount ?? items.reduce((s, i) => s + i.line_total, 0));
  const budget = Number(data.budget ?? fallbackBudget);
  const activeMax = typeof data.active_max_total === 'number' ? data.active_max_total : null;
  const effectiveCap = typeof data.effective_cap === 'number' ? data.effective_cap : activeMax !== null ? Math.min(budget, activeMax) : budget;
  const remainingBudget =
    typeof data.remaining_budget === 'number' ? data.remaining_budget : effectiveCap - total;

  const invalidItems = Array.isArray(data.invalid_items)
    ? (data.invalid_items as { dish_id: string; code: string; message: string }[])
    : [];

  return {
    restaurant_id: typeof data.restaurant_id === 'string' ? data.restaurant_id : null,
    restaurant_name: typeof data.restaurant_name === 'string' ? data.restaurant_name : null,
    restaurant_is_open: typeof data.restaurant_is_open === 'boolean' ? data.restaurant_is_open : true,
    items,
    version: Number(data.version ?? 1),
    total,
    budget,
    active_max_total: activeMax,
    effective_cap: effectiveCap,
    remaining_budget: remainingBudget,
    eta_minutes: typeof data.eta_minutes === 'number' ? data.eta_minutes : null,
    has_invalid_items: Boolean(data.has_invalid_items || invalidItems.length > 0 || items.some((i) => i.eligible === false)),
    invalid_items: invalidItems,
  };
}

export function normalizeDish(raw: Record<string, unknown>, fallbackRestaurant?: { id?: string; name?: string; cuisine?: string; is_open?: boolean; open_hours?: string; rating?: number; eta_minutes?: number }): DishRecommendation {
  // Handle nested RestaurantMatch shape: { restaurant, matching_dish, eta_minutes }
  if (raw.matching_dish && typeof raw.matching_dish === 'object') {
    const rest = (raw.restaurant && typeof raw.restaurant === 'object' ? raw.restaurant : {}) as Record<string, unknown>;
    const dish = raw.matching_dish as Record<string, unknown>;
    return normalizeDish(dish, {
      id: typeof rest.id === 'string' ? rest.id : fallbackRestaurant?.id,
      name: typeof rest.name === 'string' ? rest.name : fallbackRestaurant?.name,
      cuisine: typeof rest.cuisine === 'string' ? rest.cuisine : fallbackRestaurant?.cuisine,
      is_open: typeof rest.is_open === 'boolean' ? rest.is_open : fallbackRestaurant?.is_open,
      open_hours: typeof rest.open_hours === 'string' ? rest.open_hours : fallbackRestaurant?.open_hours,
      rating: typeof rest.rating === 'number' ? rest.rating : fallbackRestaurant?.rating,
      eta_minutes: typeof raw.eta_minutes === 'number' ? raw.eta_minutes : fallbackRestaurant?.eta_minutes,
    });
  }
  return {
    dish_id: String(raw.dish_id ?? raw.id ?? ''),
    dish_name: String(raw.dish_name ?? raw.name ?? 'Dish'),
    restaurant_id: String(raw.restaurant_id ?? fallbackRestaurant?.id ?? ''),
    restaurant_name: String(raw.restaurant_name ?? fallbackRestaurant?.name ?? 'Restaurant'),
    cuisine: typeof raw.cuisine === 'string' ? raw.cuisine : fallbackRestaurant?.cuisine,
    veg_type: (raw.veg_type as DishRecommendation['veg_type']) ?? 'veg',
    jain_friendly: Boolean(raw.jain_friendly),
    spice_level: Number(raw.spice_level ?? 0),
    allergens: Array.isArray(raw.allergens) ? raw.allergens.map(String) : [],
    price: Number(raw.price ?? raw.unit_price ?? 0),
    rating: Number(raw.rating ?? fallbackRestaurant?.rating ?? 0),
    eta_minutes: Number(raw.eta_minutes ?? raw.eta ?? fallbackRestaurant?.eta_minutes ?? 25),
    is_open: typeof raw.is_open === 'boolean' ? raw.is_open : fallbackRestaurant?.is_open ?? true,
    open_hours: typeof raw.open_hours === 'string' ? raw.open_hours : fallbackRestaurant?.open_hours,
  };
}

export function normalizePreview(raw: Record<string, unknown>): OrderPreview {
  const snapshot = (raw.snapshot && typeof raw.snapshot === 'object' ? raw.snapshot : {}) as Record<string, unknown>;
  const rawItems = Array.isArray(raw.items)
    ? raw.items
    : Array.isArray(snapshot.items)
      ? snapshot.items
      : [];

  const items = rawItems.map((entry) => {
    const it = entry as Record<string, unknown>;
    const unitPrice = Number(it.unit_price ?? it.price ?? 0);
    const quantity = Number(it.quantity ?? 1);
    return {
      dish_id: String(it.dish_id ?? it.id ?? ''),
      dish_name: String(it.dish_name ?? it.name ?? 'Dish'),
      quantity,
      unit_price: unitPrice,
      line_total: Number(it.line_total ?? unitPrice * quantity),
    };
  });

  const total = Number(raw.total ?? raw.total_amount ?? snapshot.total ?? snapshot.total_amount ?? 0);
  const stageNum = Number(raw.stage ?? (raw.requires_second_confirmation ? 2 : 1));
  const stage: 1 | 2 = stageNum === 2 ? 2 : 1;

  return {
    confirmation_id: String(raw.confirmation_id ?? ''),
    expires_at: String(raw.expires_at ?? new Date(Date.now() + 300_000).toISOString()),
    stage,
    requires_second_confirmation: Boolean(raw.requires_second_confirmation || stage === 2 || total > 2000),
    total,
    eta_minutes: Number(raw.eta_minutes ?? snapshot.eta_minutes ?? 0),
    restaurant_id: typeof (raw.restaurant_id ?? snapshot.restaurant_id) === 'string' ? String(raw.restaurant_id ?? snapshot.restaurant_id) : undefined,
    restaurant_name: typeof (raw.restaurant_name ?? snapshot.restaurant_name) === 'string' ? String(raw.restaurant_name ?? snapshot.restaurant_name) : undefined,
    address: typeof (raw.address ?? snapshot.address ?? snapshot.delivery_address) === 'string'
      ? String(raw.address ?? snapshot.address ?? snapshot.delivery_address)
      : undefined,
    location_is_estimated: typeof (raw.location_is_estimated ?? snapshot.location_is_estimated) === 'boolean'
      ? Boolean(raw.location_is_estimated ?? snapshot.location_is_estimated)
      : undefined,
    items,
    message: typeof raw.message === 'string' ? raw.message : undefined,
  };
}

export function normalizeOrder(raw: Record<string, unknown>): OrderStatusPayload {
  const snapshot = (raw.snapshot && typeof raw.snapshot === 'object' ? raw.snapshot : {}) as Record<string, unknown>;
  const rawItems = Array.isArray(raw.items) ? raw.items : Array.isArray(snapshot.items) ? snapshot.items : undefined;
  const status = String(raw.status ?? 'PLACED').toUpperCase() as OrderStatusPayload['status'];
  return {
    order_id: String(raw.order_id ?? raw.id ?? ''),
    status,
    total: Number(raw.total ?? raw.total_amount ?? snapshot.total ?? snapshot.total_amount ?? 0),
    eta_minutes: typeof (raw.eta_minutes ?? snapshot.eta_minutes) === 'number' ? Number(raw.eta_minutes ?? snapshot.eta_minutes) : undefined,
    restaurant_name: typeof (raw.restaurant_name ?? snapshot.restaurant_name) === 'string' ? String(raw.restaurant_name ?? snapshot.restaurant_name) : undefined,
    address: typeof (raw.address ?? snapshot.address ?? snapshot.delivery_address) === 'string'
      ? String(raw.address ?? snapshot.address ?? snapshot.delivery_address)
      : undefined,
    placed_at: String(raw.placed_at ?? new Date().toISOString()),
    cancelled_at: typeof raw.cancelled_at === 'string' ? raw.cancelled_at : null,
    cancellable: typeof raw.cancellable === 'boolean' ? raw.cancellable : status === 'PLACED' || status === 'ACCEPTED',
    items: rawItems?.map((entry) => {
      const it = entry as Record<string, unknown>;
      const unitPrice = Number(it.unit_price ?? it.price ?? 0);
      const quantity = Number(it.quantity ?? 1);
      return {
        dish_id: String(it.dish_id ?? it.id ?? ''),
        dish_name: String(it.dish_name ?? it.name ?? 'Dish'),
        quantity,
        unit_price: unitPrice,
        line_total: Number(it.line_total ?? unitPrice * quantity),
      };
    }),
    stage_timestamps: (raw.stage_timestamps ?? raw.timeline ?? raw.timestamps) as OrderStatusPayload['stage_timestamps'],
    refusal_reason: typeof raw.refusal_reason === 'string' ? raw.refusal_reason : undefined,
  };
}

export const api = {
  async signup(payload: SignupPayload): Promise<AuthResponse> {
    const raw = await request<Record<string, unknown>>('/api/auth/signup', {
      method: 'POST',
      json: payload,
    });
    return {
      user: normalizeProfile(raw),
      csrf_token: typeof raw.csrf_token === 'string' ? raw.csrf_token : null,
    };
  },

  async login(payload: LoginPayload): Promise<AuthResponse> {
    const raw = await request<Record<string, unknown>>('/api/auth/login', {
      method: 'POST',
      json: payload,
    });
    return {
      user: normalizeProfile(raw),
      csrf_token: typeof raw.csrf_token === 'string' ? raw.csrf_token : null,
    };
  },

  async guest(payload: GuestPayload): Promise<AuthResponse> {
    const raw = await request<Record<string, unknown>>('/api/auth/guest', {
      method: 'POST',
      json: payload,
    });
    const user = normalizeProfile(raw);
    return {
      user,
      csrf_token: typeof raw.csrf_token === 'string' ? raw.csrf_token : null,
      starter_message:
        typeof raw.starter_message === 'string'
          ? raw.starter_message
          : user.suggested_message ?? null,
    };
  },

  async logout(): Promise<void> {
    try {
      await request('/api/auth/logout', { method: 'POST' });
    } finally {
      setCsrfToken(null);
    }
  },

  async getProfile(): Promise<UserProfile> {
    const raw = await request<Record<string, unknown>>('/api/profile');
    return normalizeProfile(raw);
  },

  async updateProfile(payload: ProfilePatchPayload): Promise<UserProfile> {
    const raw = await request<Record<string, unknown>>('/api/profile', {
      method: 'PATCH',
      json: payload,
    });
    return normalizeProfile(raw);
  },

  async searchRestaurants(params: Record<string, string | number | boolean | undefined> = {}): Promise<RestaurantSummary[]> {
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) {
      if (v !== undefined && v !== '') qs.set(k, String(v));
    }
    const query = qs.toString();
    const raw = await request<Record<string, unknown> | RestaurantSummary[]>(
      `/api/restaurants${query ? `?${query}` : ''}`,
    );
    if (Array.isArray(raw)) return raw;
    return (raw.results ?? raw.restaurants ?? raw.items ?? []) as RestaurantSummary[];
  },

  async getRestaurantMenu(restaurantId: string): Promise<{ restaurant: RestaurantSummary; dishes: DishRecommendation[] }> {
    const raw = await request<Record<string, unknown>>(`/api/restaurants/${encodeURIComponent(restaurantId)}/menu`);
    const restaurant = (raw.restaurant ?? raw) as RestaurantSummary;
    const rawDishes = Array.isArray(raw.dishes) ? raw.dishes : Array.isArray(raw.items) ? raw.items : [];
    const dishes = rawDishes.map((d) =>
      normalizeDish(d as Record<string, unknown>, {
        id: restaurant.id,
        name: restaurant.name,
        cuisine: restaurant.cuisine,
        is_open: restaurant.is_open,
        open_hours: restaurant.open_hours,
      }),
    );
    return { restaurant, dishes };
  },

  async getCart(fallbackBudget = 500): Promise<CartState> {
    const raw = await request<Record<string, unknown>>('/api/cart');
    return normalizeCart(raw, fallbackBudget);
  },

  async mutateCart(payload: CartMutationPayload, fallbackBudget = 500): Promise<CartState> {
    const body = {
      ...payload,
      request_id: payload.request_id || `ui-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    };
    const raw = await request<Record<string, unknown>>('/api/cart/items', {
      method: 'POST',
      json: body,
    });
    return normalizeCart(raw, fallbackBudget);
  },

  async previewOrder(options: { max_total?: number; expected_version?: number } = {}): Promise<OrderPreview> {
    const raw = await request<Record<string, unknown>>('/api/orders/preview', {
      method: 'POST',
      json: options,
    });
    return normalizePreview(raw);
  },

  async placeOrder(confirmationId: string): Promise<
    | { kind: 'placed'; order: OrderStatusPayload }
    | { kind: 'second_confirmation'; preview: OrderPreview }
  > {
    try {
      const raw = await request<Record<string, unknown>>('/api/orders', {
        method: 'POST',
        json: { confirmation_id: confirmationId },
      });
      if (
        raw.code === 'SECOND_CONFIRMATION_REQUIRED' ||
        raw.requires_second_confirmation === true ||
        (raw.confirmation_id && !raw.order_id && !raw.id)
      ) {
        return { kind: 'second_confirmation', preview: normalizePreview(raw) };
      }
      return { kind: 'placed', order: normalizeOrder(raw) };
    } catch (err) {
      if (err instanceof ApiError && err.code === 'SECOND_CONFIRMATION_REQUIRED' && err.body?.confirmation_id) {
        return {
          kind: 'second_confirmation',
          preview: normalizePreview(err.body as unknown as Record<string, unknown>),
        };
      }
      throw err;
    }
  },

  async trackOrder(orderId: string): Promise<OrderStatusPayload> {
    const raw = await request<Record<string, unknown>>(`/api/orders/${encodeURIComponent(orderId)}`);
    return normalizeOrder(raw);
  },

  async cancelOrder(orderId: string): Promise<OrderStatusPayload> {
    const raw = await request<Record<string, unknown>>(`/api/orders/${encodeURIComponent(orderId)}/cancel`, {
      method: 'POST',
    });
    return normalizeOrder(raw);
  },
};
