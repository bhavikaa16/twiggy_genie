export type Diet = "veg" | "jain" | "eggetarian" | "nonveg";

export interface UserProfile {
  id: string;
  email: string | null;
  diet: Diet;
  allergens: string[];
  city: string;
  address: string | null;
  lat: number;
  lng: number;
  default_budget: number | null;
  is_eval: boolean;
  created_at: string;
}

export interface CartItem {
  dish_id: string;
  name: string;
  veg_type: "veg" | "egg" | "nonveg";
  unit_price: number;
  quantity: number;
  subtotal: number;
  spice_level: number;
  allergens: string[];
  prep_minutes: number;
}

export interface CartState {
  ok: boolean;
  items: CartItem[];
  restaurant: {
    id: string;
    name: string;
    city: string;
    cuisine: string;
    is_open: boolean;
  } | null;
  total: number;
  eta_minutes: number | null;
  warnings: string[];
}

export interface ConfirmPayload {
  session_id: string;
  restaurant?: { id: string; name: string; city: string } | null;
  items?: Array<{
    dish_id: string;
    name: string;
    unit_price: number;
    quantity: number;
    subtotal: number;
  }>;
  total?: number;
  delivery_address?: string | null;
  eta_minutes?: number | null;
  expires_at?: string;
  requires_confirm_high_value: boolean;
  reasons: string[];
}

export interface TimelineEntry {
  status: string;
  reached: boolean;
  at: string;
}

export interface OrderSummary {
  id: string;
  order_id: string;
  restaurant: { id: string; name: string; city: string | null };
  items: Array<{
    dish_id: string;
    name: string;
    unit_price: number;
    quantity: number;
    subtotal: number;
  }>;
  total: number;
  delivery_address: string | null;
  eta_minutes: number;
  status: string;
  timeline: TimelineEntry[];
  placed_at: string;
  cancelled_at: string | null;
}

export interface TraceEvent {
  id: string;
  name: string;
  args: Record<string, unknown>;
  ok?: boolean;
  summary?: string;
  duration_ms?: number;
  result?: unknown;
  timestamp: string;
}

export interface SuggestionRestaurant {
  id: string;
  name: string;
  cuisine: string;
  rating: number;
  eta_minutes: number;
  dishes: Array<{
    dish_id: string;
    name: string;
    price: number;
    spice_level: number;
    allergens: string[];
  }>;
}

export interface ContextSuggestionItem {
  dish_id: string;
  dish_name: string;
  restaurant_id: string;
  restaurant_name: string;
  cuisine: string;
  price: number;
  spice_level: number;
  rating: number;
  eta_mins: number;
  prompt: string;
}

export interface ContextSuggestions {
  ok: boolean;
  ist_time: string;
  meal_period: string;
  weather: string;
  filters_applied: Record<string, unknown>;
  suggestions: ContextSuggestionItem[];
  restaurants: SuggestionRestaurant[];
  notes: string[];
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "error";
  text: string;
  confirm?: ConfirmPayload;
  orderId?: string;
}

export interface ChatSessionSummary {
  id: string;
  created_at: string;
  title: string;
}

export interface UsualOrder {
  restaurantId: string;
  restaurantName: string;
  count: number;
  summary: string;
  items: Array<{ dish_id: string; name: string; quantity: number }>;
}
