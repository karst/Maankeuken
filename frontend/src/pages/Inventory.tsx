import { useRef, useState } from "react";
import {
  type ApiError, call, type LinkedReceipt, type Proposal, type Stock, type Unit, useGet, useSend,
} from "../api";
import { type Key, useText } from "../i18n";
import { Icon } from "../icons";
import { ReceiptSheet, UnitSelect } from "../sheets/ReceiptSheet";
import { amount, capital, Empty, IconButton, Loaded, NumberField, Problem, Sheet } from "../ui";
import { AISLES } from "./Shopping";

type Scan = { items: Proposal[]; warning: string | null };
type Linked = { status: string; receipts: LinkedReceipt[] };

export function Inventory() {
  const { t, date } = useText();
  const [query, setQuery] = useState("");
  const [editing, setEditing] = useState<Stock | "new" | null>(null);
  const [scanned, setScanned] = useState<Scan | null>(null);
  const [linked, setLinked] = useState<LinkedReceipt | null>(null);
  const file = useRef<HTMLInputElement>(null);
  const stock = useGet<Stock[]>("inventory");
  const waiting = useGet<Linked>("receipts/linked").data?.receipts ?? [];

  const scan = useSend((photo: File) => {
    const form = new FormData();
    form.append("file", photo);
    return call<Scan>("receipts/scan", "POST", form);
  }, setScanned);

  return (
    <main className="narrow">
      <h1>{t("inventory")}</h1>
      <div className="actions">
        <button className="btn main" disabled={scan.isPending} onClick={() => file.current!.click()}>
          <Icon name="receipt_long" />
          {t(scan.isPending ? "scanning" : "scan_receipt")}
        </button>
        <button className="btn" style={{ minHeight: 56 }} onClick={() => setEditing("new")}>
          <Icon name="add" />
          {t("add_stock")}
        </button>
        <input
          ref={file} id="receipt" type="file" accept="image/*,application/pdf" className="sr" tabIndex={-1} aria-label={t("scan_receipt")}
          onChange={(e) => {
            const photo = e.target.files?.[0];
            if (photo) scan.mutate(photo);
            e.target.value = "";
          }}
        />
      </div>
      {scan.isPending && <div className="loader s" />}
      <Problem error={scan.error} />
      {waiting.length > 0 && (
        <div className="notice">
          <Icon name="receipt_long" />
          <b className="grow">{waiting.length === 1 ? t("linked_waiting_1") : t("linked_waiting", waiting.length)}</b>
          <button className="btn" onClick={() => setLinked(waiting[0])}>
            {t("review")}
          </button>
        </div>
      )}
      <Loaded query={stock}>
        {(all) => {
          if (!all.length) {
            return <Empty icon="kitchen" title={t("inventory_empty")} text={t("inventory_empty_text")} />;
          }
          const found = all.filter((s) => s.name.toLowerCase().includes(query.toLowerCase().trim()));
          return (
            <>
              <div className="search">
                <Icon name="search" />
                <input id="stock-search" type="search" className="field" placeholder={t("search_stock")} aria-label={t("search_stock")} value={query} onChange={(e) => setQuery(e.target.value)} />
              </div>
              {!found.length && <Empty icon="search" title={t("no_match")} text="" />}
              {AISLES.map((aisle) => {
                const rows = found.filter((s) => s.aisle === aisle);
                if (!rows.length) return null;
                return (
                  <section className="aisle" key={aisle}>
                    <h3>{t(`aisle_${aisle}` as Key)}</h3>
                    <div className="stack">
                      {rows.map((s) => (
                        <Row key={s.id} stock={s} onEdit={() => setEditing(s)} />
                      ))}
                    </div>
                  </section>
                );
              })}
            </>
          );
        }}
      </Loaded>
      {editing && <StockSheet stock={editing === "new" ? null : editing} onClose={() => setEditing(null)} />}
      {scanned && <ReceiptSheet items={scanned.items} warning={scanned.warning} onClose={() => setScanned(null)} />}
      {linked && (
        <ReceiptSheet
          key={linked.ref}
          title={`${linked.shop}, ${date(linked.date, { day: "numeric", month: "short" })}`}
          items={linked.items}
          receipt={linked.ref}
          onClose={() => setLinked(null)}
        />
      )}
    </main>
  );
}

function Row({ stock, onEdit }: { stock: Stock; onEdit: () => void }) {
  const text = useText();
  const { t } = text;
  const step = stock.unit === "pcs" ? 1 : stock.qty > 1000 ? 250 : stock.qty > 200 ? 100 : 50;
  const change = useSend((qty: number) => call(`inventory/${stock.id}`, "PATCH", { qty }));
  return (
    <div className="line" style={{ paddingRight: 6, gap: 4 }}>
      <button className="grow" style={{ textAlign: "left", minHeight: 48 }} onClick={onEdit}>
        <b style={{ display: "block" }}>{capital(stock.name)}</b>
        <small className="num">{amount(text, stock.qty, stock.unit, stock.food)}</small>
      </button>
      <IconButton icon="remove" className="tonal" label={`${t("less")}: ${stock.name}`} onClick={() => !change.isPending && change.mutate(Math.max(0, stock.qty - step))} />
      <IconButton icon="add" className="tonal" label={`${t("more")}: ${stock.name}`} onClick={() => !change.isPending && change.mutate(stock.qty + step)} />
    </div>
  );
}

function StockSheet({ stock, onClose }: { stock: Stock | null; onClose: () => void }) {
  const { t } = useText();
  const [name, setName] = useState(stock?.name ?? "");
  const [qty, setQty] = useState(stock?.qty ?? 1);
  const [unit, setUnit] = useState<Unit>(stock?.unit ?? "pcs");
  const save = useSend(
    () =>
      stock
        ? call(`inventory/${stock.id}`, "PATCH", { name, qty, unit })
        : call("inventory", "POST", { items: [{ name, qty, unit }] }),
    onClose,
  );
  const remove = useSend(() => call(`inventory/${stock!.id}`, "DELETE"), onClose);
  return (
    <Sheet title={stock?.name ?? t("add_stock")} onClose={onClose}>
      <form
        style={{ display: "grid", gap: 18 }}
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <label className="f">
          {t("product")}
          <input id="stock-name" className="field" required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <div className="row">
          <b className="grow">{t("amount")}</b>
          <NumberField id="stock-qty" label={t("amount")} value={qty} onChange={setQty} />
          <UnitSelect id="stock-unit" value={unit} onChange={setUnit} />
        </div>
        <Problem error={(save.error ?? remove.error) as ApiError} />
        <button className="btn main wide" disabled={!name.trim() || (!stock && !qty) || save.isPending}>
          {t("save")}
        </button>
      </form>
      {stock && (
        <button className="btn danger" disabled={remove.isPending} onClick={() => remove.mutate()}>
          <Icon name="delete" />
          {t("delete")}
        </button>
      )}
    </Sheet>
  );
}
