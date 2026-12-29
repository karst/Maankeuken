import { useState } from "react";
import { call, type Proposal, type Unit, useSend } from "../api";
import { useText } from "../i18n";
import { NumberField, Problem, Sheet, useToast } from "../ui";

/** Shows what was read from a receipt, to correct before it goes into the pantry. */
export function ReceiptSheet(props: {
  items: Proposal[]; title?: string; receipt?: string; warning?: string | null; onClose: () => void;
}) {
  const { t, error } = useText();
  const toast = useToast();
  const [items, setItems] = useState(props.items);
  const kept = items.filter((i) => i.keep && i.qty > 0 && i.name.trim());
  const set = (index: number, change: Partial<Proposal>) =>
    setItems(items.map((item, i) => (i === index ? { ...item, ...change } : item)));

  const save = useSend(
    () =>
      call("inventory", "POST", {
        items: kept.map(({ name, food, qty, unit }) => ({ name, food, qty, unit })),
        receipt: props.receipt ?? null,
      }),
    () => {
      toast(t("added_n", kept.length));
      props.onClose();
    },
  );
  const skip = useSend(() => call(`receipts/linked/${props.receipt}/skip`, "POST"), props.onClose);

  return (
    <Sheet title={props.title ?? t("receipt_found")} onClose={props.onClose}>
      <p>{t("receipt_help")}</p>
      {props.warning && <p className="bad">{error(props.warning)}</p>}
      <div className="stack">
        {items.map((item, i) => (
          <div key={i} className="line" style={{ flexWrap: "wrap", opacity: item.keep ? 1 : 0.6 }}>
            <input type="checkbox" id={`keep-${i}`} aria-label={item.name} checked={item.keep} onChange={(e) => set(i, { keep: e.target.checked })} />
            <input
              className="field grow" style={{ flexBasis: 170, background: "transparent", paddingLeft: 0, fontWeight: 600 }}
              id={`name-${i}`} aria-label={t("product")} maxLength={120} value={item.name}
              // Another name is another food, so what was recognised no longer counts.
              onChange={(e) => set(i, { name: e.target.value, food: "" })}
            />
            <div className="row" style={{ gap: 6, marginLeft: "auto" }}>
              {item.guessed && <span title={t("receipt_help")}>~</span>}
              <NumberField id={`qty-${i}`} label={`${t("amount")} ${item.name}`} value={item.qty} onChange={(qty) => set(i, { qty, guessed: false })} />
              <UnitSelect id={`unit-${i}`} value={item.unit} onChange={(unit) => set(i, { unit })} />
            </div>
          </div>
        ))}
      </div>
      <Problem error={save.error ?? skip.error} />
      <button className="btn main wide" disabled={!kept.length || save.isPending} onClick={() => save.mutate()}>
        {t("to_inventory", kept.length)}
      </button>
      {props.receipt && (
        <button className="btn" disabled={skip.isPending} onClick={() => skip.mutate()}>
          {t("skip")}
        </button>
      )}
    </Sheet>
  );
}

export function UnitSelect(props: { id: string; value: Unit; onChange: (unit: Unit) => void }) {
  const { t } = useText();
  return (
    <select id={props.id} className="field" style={{ width: "6rem", paddingInline: 12 }} aria-label={t("unit")} value={props.value} onChange={(e) => props.onChange(e.target.value as Unit)}>
      <option value="g">g</option>
      <option value="ml">ml</option>
      <option value="pcs">{t("pcs")}</option>
    </select>
  );
}
