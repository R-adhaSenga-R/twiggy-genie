// Types and calls for the Twiggy REST API. They mirror backend/app/schemas.py.

export interface Me {
  email: string | null;
  name: string;
  city: string;
  area: string;
  address_line: string;
  diet: Diet;
  allergens: string[];
  budget: number | null;
}
export type Diet = "veg" | "jain" | "eggetarian" | "nonveg";
export type Profile = Omit<Me, "email" | "name">;

export interface Options {
  areas: Record<string, string[]>;
  allergens: string[];
  diets: Diet[];
}
export interface Restaurant {
  id: string;
  name: string;
  city: string;
  cuisine: string;
  rating: number;
  price_band: number;
  open_hours: string;
  is_open: boolean;
}
export interface Dish {
  id: string;
  name: string;
  price: number;
  veg_type: "veg" | "egg" | "nonveg";
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  rating: number;
  eta_minutes: number | null;
}
export interface MenuDish extends Dish {
  can_order: boolean;
  blocked_reason: string | null;
}
export interface Hit {
  restaurant: Restaurant;
  dishes: Dish[];
}
export interface SearchResult {
  results: Hit[];
  matching_dishes: number;
  hidden: { allergen: number; allergens_involved: string[]; diet: number };
}
export interface Menu {
  restaurant: Restaurant;
  dishes: MenuDish[];
}
export interface Issue {
  code: string;
  message: string;
}
export interface Cart {
  restaurant: Restaurant | null;
  items: {
    dish_id: string;
    name: string;
    quantity: number;
    unit_price: number;
    line_total: number;
    veg_type: Dish["veg_type"];
  }[];
  total: number;
  eta_minutes: number | null;
  allergens_avoided: string[];
  chat_allergens: string[];
  max_total: number | null;
  blocking_issues: Issue[];
  warnings: Issue[];
}
export interface Preview {
  confirmation_id: string;
  expires_at: string;
  cart: Cart;
  deliver_to: string;
  needs_second_confirmation: boolean;
}
export type OrderStatus =
  | "PLACED"
  | "ACCEPTED"
  | "PREPARING"
  | "OUT_FOR_DELIVERY"
  | "DELIVERED"
  | "CANCELLED";
export interface Order {
  order_id: string;
  status: OrderStatus;
  restaurant: string;
  items: { dish_id: string; name: string; unit_price: number; quantity: number }[];
  total: number;
  eta_minutes: number;
  deliver_to: string;
  placed_at: string;
  history: { status: OrderStatus; at: string }[];
  can_cancel: boolean;
}
export interface PlaceResult {
  result: "ORDER_CREATED" | "SECOND_CONFIRMATION_REQUIRED";
  order: Order | null;
  confirmation_id: string | null;
}
export interface Step {
  id: string;
  name: string;
  args: Record<string, unknown>;
  ok: boolean;
  summary: string;
  error: string | null;
}
export type ChatEvent =
  | { type: "start"; conversation_id: string }
  | { type: "text"; text: string }
  | { type: "tool_start"; id: string; name: string }
  | ({ type: "tool_end"; result: unknown } & Step)
  | { type: "done" }
  | { type: "error"; code: string; message: string };
export interface McpToken {
  id: string;
  label: string;
  created_at: string;
  expires_at: string;
}

export class ApiError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

let signedOut: (byChoice: boolean) => void = () => {};
/** Runs when the session is over, whichever part of the page finds out first. */
export function onSignedOut(run: (byChoice: boolean) => void) {
  signedOut = run;
}

async function toError(response: Response): Promise<ApiError> {
  const body = await response.json().catch(() => null);
  if (body?.error) return new ApiError(body.error.code, body.error.message, response.status);
  // FastAPI's own validation errors: show the first one in plain words.
  const first = body?.detail?.[0];
  const field = first?.loc?.at(-1);
  const text = first ? `${field}: ${String(first.msg).replace("Value error, ", "")}` : null;
  return new ApiError("ERROR", text ?? "Something went wrong. Please try again.", response.status);
}

async function send(path: string, method: string, body?: unknown, signal?: AbortSignal) {
  const response = await fetch(`/api${path}`, {
    method,
    signal,
    headers: body === undefined ? {} : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  }).catch((error: Error) => {
    if (error.name === "AbortError") throw error;
    throw new ApiError("OFFLINE", "Twiggy cannot be reached. Check your connection.", 0);
  });
  if (!response.ok) {
    const error = await toError(response);
    if (error.code === "NOT_SIGNED_IN") signedOut(path === "/auth/logout");
    throw error;
  }
  return response;
}

async function call<T>(path: string, method = "GET", body?: unknown, signal?: AbortSignal) {
  const response = await send(path, method, body, signal);
  return (response.status === 204 ? undefined : await response.json()) as T;
}

export const api = {
  options: () => call<Options>("/options"),
  me: () => call<Me>("/me"),
  signUp: (body: Profile & { email: string; password: string; name: string }) =>
    call<Me>("/auth/signup", "POST", body),
  logIn: (email: string, password: string) =>
    call<Me>("/auth/login", "POST", { email, password }),
  logOut: () => call<void>("/auth/logout", "POST").then(() => signedOut(true)),
  saveProfile: (profile: Profile) => call<Me>("/me", "PUT", profile),
  tokens: () => call<McpToken[]>("/tokens"),
  createToken: (label: string) => call<{ token: string }>("/tokens", "POST", { label }),
  revokeToken: (id: string) => call<void>(`/tokens/${id}`, "DELETE"),

  search: (params: Record<string, string | number | undefined>, signal?: AbortSignal) => {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(params)) if (value) query.set(key, String(value));
    return call<SearchResult>(`/search?${query}`, "GET", undefined, signal);
  },
  menu: (id: string) => call<Menu>(`/restaurants/${id}/menu`),
  cart: () => call<Cart>("/cart"),
  addToCart: (dish_id: string) => call<Cart>("/cart/items", "POST", { dish_id }),
  setQuantity: (dishId: string, quantity: number) =>
    call<Cart>(`/cart/items/${dishId}`, "PUT", { quantity }),
  clearCart: () => call<Cart>("/cart", "DELETE"),
  forgetChatAllergens: () => call<Cart>("/cart/allergens", "DELETE"),
  /** A new limit replaces the one that the user told Genie. */
  preview: (newLimit?: number) => call<Preview>("/cart/preview", "POST", { max_total: newLimit }),
  place: (confirmation_id: string) =>
    call<PlaceResult>("/orders", "POST", { confirmation_id }),
  orders: () => call<{ orders: Order[] }>("/orders"),
  cancel: (id: string) => call<Order>(`/orders/${id}/cancel`, "POST"),

  history: () =>
    call<{
      conversation_id: string | null;
      messages: { role: "user" | "genie"; text: string; trace: Step[] }[];
    }>("/chat"),

  /** Send a message and pass on each event as it arrives. */
  async chat(message: string, conversationId: string | null, onEvent: (e: ChatEvent) => void) {
    const response = await send("/chat", "POST", { message, conversation_id: conversationId });
    const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader();
    let buffer = "";
    let finished = false;
    for (;;) {
      const { done, value } = await reader.read();
      if (done && finished) return;
      if (done) throw new Error("The stream ended early");
      buffer += value;
      const blocks = buffer.split("\n\n");
      buffer = blocks.pop()!;
      for (const block of blocks) {
        if (!block.startsWith("data: ")) continue;
        const event = JSON.parse(block.slice(6)) as ChatEvent;
        finished = event.type === "done" || event.type === "error";
        onEvent(event);
      }
    }
  },
};
