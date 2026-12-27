export type City =
  | 'Bengaluru'
  | 'Chennai'
  | 'Delhi'
  | 'Hyderabad'
  | 'Mumbai'
  | 'Pune';

export type Diet = 'veg' | 'jain' | 'eggetarian' | 'nonveg';

export type Allergen =
  | 'peanut'
  | 'tree_nut'
  | 'dairy'
  | 'gluten'
  | 'soy'
  | 'egg'
  | 'shellfish';

export type VegType = 'veg' | 'egg' | 'nonveg';

export type PersonaId = 'ananya' | 'rahul' | 'priya';

export type OrderStatus =
  | 'PLACED'
  | 'ACCEPTED'
  | 'PREPARING'
  | 'OUT_FOR_DELIVERY'
  | 'DELIVERED'
  | 'CANCELLED';

export interface UserProfile {
  id: string;
  kind?: 'registered' | 'guest' | 'persona' | 'eval';
  name: string;
  email?: string | null;
  city: City;
  address?: string | null;
  lat: number;
  lng: number;
  location_is_estimated: boolean;
  diet: Diet;
  allergens: string[];
  budget: number;
  profile_version?: number;
  suggested_message?: string | null;
  csrf_token?: string | null;
}

export interface AuthResponse {
  user: UserProfile;
  csrf_token?: string | null;
  starter_message?: string | null;
}

export interface SignupPayload {
  name: string;
  email: string;
  password: string;
  city: City;
  diet: Diet;
  allergens: string[];
  budget: number;
  address?: string;
  lat?: number;
  lng?: number;
}

export interface LoginPayload {
  email: string;
  password: string;
}

export interface GuestPayload {
  persona?: PersonaId;
  name?: string;
  city?: City;
  diet?: Diet;
  allergens?: string[];
  budget?: number;
  address?: string;
  lat?: number;
  lng?: number;
}

export interface ProfilePatchPayload {
  name?: string;
  city?: City;
  address?: string;
  lat?: number;
  lng?: number;
  diet?: Diet;
  allergens?: string[];
  budget?: number;
}

export interface DishRecommendation {
  dish_id: string;
  dish_name: string;
  restaurant_id: string;
  restaurant_name: string;
  cuisine?: string;
  veg_type: VegType;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  price: number;
  rating: number;
  eta_minutes: number;
  is_open?: boolean;
  open_hours?: string;
}

export interface RestaurantSummary {
  id: string;
  name: string;
  city: City;
  cuisine: string;
  rating: number;
  open_hours?: string;
  is_open: boolean;
  eta_minutes?: number;
  matching_dish?: DishRecommendation;
  dishes?: DishRecommendation[];
}

export interface CartItem {
  dish_id: string;
  dish_name: string;
  veg_type?: VegType;
  jain_friendly?: boolean;
  spice_level?: number;
  allergens?: string[];
  unit_price: number;
  quantity: number;
  line_total: number;
  prep_minutes?: number;
  eligible?: boolean;
  invalid_reason?: string | null;
  invalid_code?: string | null;
}

export interface CartState {
  restaurant_id: string | null;
  restaurant_name: string | null;
  restaurant_is_open?: boolean;
  items: CartItem[];
  version: number;
  total: number;
  budget: number;
  active_max_total?: number | null;
  effective_cap?: number;
  remaining_budget: number;
  eta_minutes?: number | null;
  has_invalid_items?: boolean;
  invalid_items?: { dish_id: string; code: string; message: string }[];
}

export interface CartMutationPayload {
  action: 'add' | 'set_quantity' | 'remove' | 'clear' | 'swap';
  dish_id?: string;
  replacement_dish_id?: string;
  quantity?: number;
  expected_version?: number;
  max_total?: number;
  request_id?: string;
}

export interface PreviewSnapshotItem {
  dish_id: string;
  dish_name: string;
  quantity: number;
  unit_price: number;
  line_total: number;
}

export interface OrderPreview {
  confirmation_id: string;
  expires_at: string;
  stage: 1 | 2;
  requires_second_confirmation: boolean;
  total: number;
  eta_minutes: number;
  restaurant_id?: string;
  restaurant_name?: string;
  address?: string;
  location_is_estimated?: boolean;
  items: PreviewSnapshotItem[];
  message?: string;
  invalidated?: boolean;
}

export interface OrderStatusPayload {
  order_id: string;
  status: OrderStatus;
  total: number;
  eta_minutes?: number;
  restaurant_name?: string;
  address?: string;
  placed_at: string;
  cancelled_at?: string | null;
  cancellable: boolean;
  items?: PreviewSnapshotItem[];
  stage_timestamps?: Partial<Record<OrderStatus, string>>;
  refusal_reason?: string;
}

export interface ToolTraceEntry {
  id: string;
  tool_name: string;
  status: 'running' | 'ok' | 'error';
  duration_ms?: number;
  code?: string;
  summary?: string;
  started_at: number;
}

export interface ChatActionPayload {
  type:
    | 'add'
    | 'set_quantity'
    | 'remove'
    | 'clear'
    | 'swap'
    | 'preview'
    | 'confirm'
    | 'reject'
    | 'cancel_order';
  dish_id?: string;
  replacement_dish_id?: string;
  quantity?: number;
  confirmation_id?: string;
  order_id?: string;
  expected_version?: number;
  request_id?: string;
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant' | 'system';
  text: string;
  timestamp: string;
  error?: boolean;
  recommendations?: DishRecommendation[];
  traces?: ToolTraceEntry[];
  preview?: OrderPreview;
  order?: OrderStatusPayload;
  showQuickReplies?: boolean;
}

export interface ApiErrorBody {
  code?: string;
  message?: string;
  detail?: string | { msg?: string }[];
  details?: {
    prospective_total?: number;
    cap?: number;
    [key: string]: unknown;
  };
  alternatives?: DishRecommendation[];
  confirmation_id?: string;
  expires_at?: string;
  stage?: 1 | 2;
  requires_second_confirmation?: boolean;
  total?: number;
}

export type SseEventName =
  | 'text_delta'
  | 'tool_start'
  | 'tool_end'
  | 'recommendations'
  | 'cart'
  | 'preview'
  | 'order'
  | 'error'
  | 'done';

export interface SseEvent {
  id?: string;
  event: SseEventName;
  data: Record<string, unknown>;
}
