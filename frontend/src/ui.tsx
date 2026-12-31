import {
  createContext, type ReactNode, useContext, useEffect, useRef, useState,
} from "react";
import type { ApiError, Category, Tokens, Unit } from "./api";
import { type Key, type Translator, useText } from "./i18n";
import { Blob, Icon, type IconName } from "./icons";

export const CATEGORIES: Record<Category, { icon: IconName; waves: number; depth: number }> = {
  airfryer: { icon: "airfryer", waves: 12, depth: 0.06 },
  instant_pot: { icon: "multicooker", waves: 6, depth: 0.09 },
  oven: { icon: "oven_gen", waves: 4, depth: 0.14 },
  stove: { icon: "skillet", waves: 8, depth: 0.09 },
  microwave: { icon: "microwave_gen", waves: 5, depth: 0.1 },
  raw: { icon: "nutrition", waves: 3, depth: 0.13 },
  deep_fry: { icon: "fryer", waves: 10, depth: 0.08 },
  mix: { icon: "blender", waves: 7, depth: 0.1 },
};

export function Picture(props: { category: Category; image: string | null; thumb?: boolean }) {
  const look = CATEGORIES[props.category];
  return (
    <div className={`pic c-${props.category} ${props.thumb ? "thumb" : ""}`}>
      {props.image ? (
        <img src={`/api/images/${props.image}`} alt="" loading="lazy" />
      ) : (
        <>
          <Blob waves={look.waves} depth={look.depth} />
          <Icon name={look.icon} className="sym" />
        </>
      )}
    </div>
  );
}

export function IconButton(props: {
  icon: IconName; label: string; onClick?: () => void; className?: string; pressed?: boolean;
}) {
  return (
    <button
      type="button"
      className={`icon ${props.className ?? ""} ${props.pressed ? "on" : ""}`}
      aria-label={props.label}
      aria-pressed={props.pressed}
      onClick={props.onClick}
    >
      <Icon name={props.icon} />
    </button>
  );
}

export function Stepper(props: {
  value: number; onChange: (value: number) => void; min?: number; max?: number; label: string;
}) {
  const { t } = useText();
  const { value, onChange, min = 1, max = 50 } = props;
  return (
    <div className="stepper" role="group" aria-label={props.label}>
      <button type="button" aria-label={t("less")} disabled={value <= min} onClick={() => onChange(value - 1)}>
        <Icon name="remove" />
      </button>
      <b aria-live="polite">{value}</b>
      <button type="button" aria-label={t("more")} disabled={value >= max} onClick={() => onChange(value + 1)}>
        <Icon name="add" />
      </button>
    </div>
  );
}

export function Group<T extends string>(props: {
  options: { value: T; label: string; icon?: IconName }[]; value: T; onChange: (value: T) => void; label: string;
}) {
  return (
    <div className="group" role="group" aria-label={props.label}>
      {props.options.map((o) => (
        <button type="button" key={o.value} aria-pressed={o.value === props.value} onClick={() => props.onChange(o.value)}>
          {o.icon && <Icon name={o.icon} />}
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Sheet(props: { title: string; onClose: () => void; children: ReactNode }) {
  const { t } = useText();
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current!;
    if (!dialog.open) dialog.showModal();
    document.documentElement.style.overflow = "hidden";
    return () => {
      document.documentElement.style.overflow = "";
      dialog.close();
    };
  }, []);
  return (
    <dialog
      ref={ref}
      className="sheet"
      aria-label={props.title}
      onCancel={(e) => {
        if (e.target !== ref.current) return; // a file input also sends cancel
        e.preventDefault();
        props.onClose();
      }}
      onClick={(e) => e.target === ref.current && props.onClose()}
    >
      <div className="in">
        <div className="head">
          <h2>{props.title}</h2>
          <IconButton icon="close" label={t("close")} className="tonal" onClick={props.onClose} />
        </div>
        {props.children}
      </div>
    </dialog>
  );
}

export function Empty(props: { icon: IconName; title: string; text: string; children?: ReactNode }) {
  return (
    <div className="empty">
      <div className="art">
        <Blob waves={9} depth={0.08} />
        <Icon name={props.icon} className="sym" />
      </div>
      <h2>{props.title}</h2>
      <p>{props.text}</p>
      {props.children}
    </div>
  );
}

export function Loading() {
  const { t } = useText();
  return (
    <div role="status">
      <div className="loader s" />
      <span className="sr">{t("loading")}</span>
    </div>
  );
}

export function Problem({ error }: { error: ApiError | null | undefined }) {
  const { error: text } = useText();
  return error ? (
    <p className="bad" role="alert">
      {text(error.code)}
    </p>
  ) : null;
}

/** Shows the page once the data is there; an error only when there is nothing to show. */
export function Loaded<T>(props: {
  query: { data: T | undefined; error: unknown }; children: (data: T) => ReactNode;
}) {
  if (props.query.data !== undefined) return props.children(props.query.data);
  return props.query.error ? <Problem error={props.query.error as ApiError} /> : <Loading />;
}

const ToastContext = createContext<(text: string) => void>(() => {});
export const useToast = () => useContext(ToastContext);
export function Toasts({ children }: { children: ReactNode }) {
  const [toast, setToast] = useState<{ text: string; id: number } | null>(null);
  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(null), 3500);
    return () => clearTimeout(timer);
  }, [toast]);
  return (
    <ToastContext.Provider value={(text) => setToast({ text, id: Date.now() })}>
      {children}
      <div aria-live="polite">
        {toast && (
          <div className="toast" key={toast.id}>
            {toast.text}
          </div>
        )}
      </div>
    </ToastContext.Provider>
  );
}

/** "Nog 3 tokens, nieuw op ma 4 januari", or how many were used when there is no limit. */
export function TokensLeft({ tokens }: { tokens: Tokens }) {
  const { t, date } = useText();
  if (tokens.left === null) {
    return <>{`${t("unlimited")}, ${t(`used_${tokens.period}`, tokens.used)}`}</>;
  }
  const day = date(tokens.refills_on, { weekday: "short", day: "numeric", month: "long" });
  const left = tokens.left === 1 ? t("tokens_left_1") : t("tokens_left", tokens.left);
  return <>{`${left}, ${t("tokens_refill", day)}`}</>;
}

/** "1,5 kg", "250 g", "3 stuks". */
export function amount(text: Translator, qty: number, unit: Unit, food = ""): string {
  if (unit === "pcs") {
    const names = food === "garlic" ? (["clove", "cloves"] as const) : (["pc", "pcs"] as const);
    return `${text.number(qty)} ${text.t(names[qty === 1 ? 0 : 1])}`;
  }
  if (qty >= 1000) return `${text.number(qty / 1000, 2)} ${unit === "g" ? "kg" : "l"}`;
  return `${text.number(qty, qty < 10 ? 1 : 0)} ${unit}`;
}

const UNIT_NAMES: Record<string, [string, string]> = {
  tbsp: ["el", "tbsp"], tsp: ["tl", "tsp"], cup: ["kop", "cup"], pcs: ["", ""],
  clove: ["teen", "clove"], pack: ["pak", "pack"], pinch: ["snuf", "pinch"],
};
export function ingredientAmount(text: Translator, qty: number | null, unit: string): string {
  const name = UNIT_NAMES[unit]?.[text.lang === "nl" ? 0 : 1] ?? unit;
  if (!qty) return name;
  const rounded = qty >= 50 ? Math.round(qty) : qty;
  return `${text.number(rounded, qty >= 10 ? 0 : 2)} ${name}`.trim();
}

/** A number field that can be empty or half typed without jumping back. */
export function NumberField(props: {
  value: number; onChange: (value: number) => void; label: string; id?: string;
}) {
  const [draft, setDraft] = useState(String(props.value));
  const last = useRef(props.value);
  if (props.value !== last.current) {
    last.current = props.value;
    if (parse(draft) !== props.value) setDraft(String(props.value));
  }
  return (
    <input
      id={props.id}
      className="field num"
      style={{ width: "6.5rem", textAlign: "right" }}
      inputMode="decimal"
      aria-label={props.label}
      value={draft}
      onFocus={(e) => e.target.select()}
      onChange={(e) => {
        setDraft(e.target.value);
        const value = parse(e.target.value);
        if (value !== null) {
          last.current = value;
          props.onChange(value);
        }
      }}
    />
  );
}
function parse(text: string): number | null {
  const value = Number(text.trim().replace(",", "."));
  return text.trim() && Number.isFinite(value) && value >= 0 ? value : null;
}

/** Recipes write ingredients in lower case; as the title of a row they get a capital. */
export const capital = (name: string) => name.charAt(0).toUpperCase() + name.slice(1);

export const categoryName = (text: Translator, category: Category) => text.t(category as Key);
