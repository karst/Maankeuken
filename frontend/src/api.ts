import { QueryClient, useMutation, useQuery } from "@tanstack/react-query";

export type Category =
  | "airfryer" | "instant_pot" | "oven" | "stove" | "microwave" | "raw" | "deep_fry" | "mix";
export type Unit = "g" | "ml" | "pcs";
export type Mode = "fresh" | "cooked" | "raw";

export type Advice = {
  verdict: "cook_ahead" | "prep_raw" | "fresh";
  score: 1 | 2 | 3 | 4 | 5;
  cooked_days: number;
  raw_days: number;
  raw_limit: string | null;
  freezer: "good" | "fair" | "poor";
  freezer_months: number;
  raw_freezer: boolean;
  reheat_in: "airfryer" | "oven" | "stove_or_microwave" | null;
  reasons: string[];
  tip: string;
};
type RecipeBase = {
  id: number;
  title: string;
  category: Category;
  servings: number;
  minutes: number | null;
  pinned: 0 | 1;
  in_book: boolean;
  can_edit: boolean;
  added_by: string | null;
  needs_check: 0 | 1;
  image: string | null;
  source_url: string | null;
  advice: Advice;
};
export type RecipeCard = RecipeBase & { foods: string[] };
/** A line in the browser with everyone's recipes. */
export type SharedRecipe = {
  id: number;
  title: string;
  category: Category;
  minutes: number | null;
  foods: string[];
  added_by: string | null;
  in_book: 0 | 1;
};
export type Ingredient = { qty: number | null; unit: string; name: string; note: string };
export type Recipe = RecipeBase & { ingredients: Ingredient[]; steps: string[]; notes: string };

export type Meal = { id: number; date: string; servings: number; keep: "fridge" | "freezer" | "too_long" };
export type Batch = {
  id: number;
  recipe_id: number;
  title: string;
  category: Category;
  image: string | null;
  cook_date: string;
  mode: Mode;
  done_at: string | null;
  meals: Meal[];
};
export type Line = {
  key: string;
  name: string;
  aisle: string;
  qty: number;
  unit: Unit;
  need: number;
  have: number;
  recipes: string[];
  ticked: boolean;
  extra_id: number | null;
};
export type Shopping = { week: string; items: Line[]; check: Line[]; covered: Line[] };
export type Stock = { id: number; name: string; food: string; qty: number; unit: Unit; aisle: string };
export type Proposal = {
  name: string; food: string; qty: number; unit: Unit; guessed: boolean; keep: boolean;
};
export type LinkedReceipt = { ref: string; date: string; shop: string; items: Proposal[] };
export type Leftover = {
  id: number; name: string; unit: Unit; had: number; left: number; sure: boolean;
};
export type ImportJob = {
  id: number;
  status: "working" | "done" | "failed";
  step: "waiting" | "fetching" | "watching" | "reading";
  error: string | null;
  recipe_id: number | null;
};
export type Period = "day" | "week" | "month";
export type Tokens = {
  limit: number | null; period: Period; used: number; left: number | null; refills_on: string;
};
export type Me = { id: number; name: string; manager: 0 | 1 };
export type Status = { is_set_up: boolean; language: "nl" | "en"; user: Me | null };
export type Account = {
  id: number;
  name: string;
  manager: 0 | 1;
  active: 0 | 1;
  created_at: string;
  tokens: Tokens;
  kitchen_with: { id: number; name: string }[];
};
export type Settings = {
  name: string;
  manager: 0 | 1;
  tokens: Tokens;
  language: "nl" | "en";
  fridge_rule: "nl" | "us";
  household: number;
  reader: string | null;
};

export class ApiError extends Error {
  constructor(public code: string, public status: number) {
    super(code);
  }
}

export async function call<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  let answer: Response;
  try {
    const form = body instanceof FormData;
    answer = await fetch(`/api/${path}`, {
      method,
      headers: body && !form ? { "content-type": "application/json" } : undefined,
      body: form ? body : body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError("offline", 0);
  }
  const data = await answer.json().catch(() => null);
  if (!answer.ok) {
    if (answer.status === 401 && !path.startsWith("auth/")) {
      queries.invalidateQueries({ queryKey: ["auth"] });
    }
    throw new ApiError(typeof data?.detail === "string" ? data.detail : "unknown", answer.status);
  }
  return data as T;
}

export const queries = new QueryClient({
  defaultOptions: {
    queries: { staleTime: 10_000, retry: (n, e) => n < 2 && (e as ApiError).status === 0 },
  },
});

export const useGet = <T>(path: string, enabled = true) =>
  useQuery({ queryKey: path.split(/[/?]/), queryFn: () => call<T>(path), enabled });

/** Changes something, then loads again what may be different because of it. */
export const useSend = <T = unknown, V = void>(
  send: (input: V) => Promise<T>,
  onDone?: (result: T, input: V) => void,
) =>
  useMutation<T, ApiError, V>({
    mutationFn: send,
    onSuccess: (result, input) => onDone?.(result, input),
    onSettled: () => queries.invalidateQueries({ predicate: (q) => q.queryKey[0] !== "auth" }),
  });

export const useMe = () => useGet<Status>("auth/status").data?.user;
/** People who asked for an account, for the manager. */
export function useRequests(): { id: number; name: string }[] {
  const manager = !!useMe()?.manager;
  const notices = useQuery({
    queryKey: ["notices"],
    queryFn: () => call<{ requests: { id: number; name: string }[] }>("notices"),
    enabled: manager,
    refetchInterval: 60_000,
  });
  return (manager && notices.data?.requests) || [];
}

export const today = () => iso(new Date());
export function iso(date: Date): string {
  const two = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${two(date.getMonth() + 1)}-${two(date.getDate())}`;
}
export function addDays(day: string, n: number): string {
  const date = new Date(`${day}T12:00`);
  date.setDate(date.getDate() + n);
  return iso(date);
}
export function daysBetween(from: string, to: string): number {
  return Math.round((Date.parse(`${to}T12:00Z`) - Date.parse(`${from}T12:00Z`)) / 86_400_000);
}
export function monday(day: string): string {
  return addDays(day, -((new Date(`${day}T12:00`).getDay() + 6) % 7));
}
export function weekNumber(day: string): number {
  const thursday = new Date(`${addDays(monday(day), 3)}T12:00`);
  const start = new Date(thursday.getFullYear(), 0, 1, 12);
  return 1 + Math.floor((thursday.getTime() - start.getTime()) / 86_400_000 / 7);
}
