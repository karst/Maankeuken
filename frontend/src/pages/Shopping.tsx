import { useState } from "react";
import { call, type Line, monday, type Shopping as List, today, useGet, useSend } from "../api";
import { type Key, useText } from "../i18n";
import { Icon } from "../icons";
import { amount, capital, Empty, IconButton, Loaded, Problem, useToast } from "../ui";
import { WeekBar } from "./Plan";

export const AISLES = ["produce", "meat", "dairy", "bread", "pantry", "seasoning", "frozen", "drinks", "other"];

export function Shopping() {
  const { t } = useText();
  const [week, setWeek] = useState(monday(today()));
  const query = useGet<List>(`shopping?week=${week}`);
  return (
    <main className="narrow">
      <h1>{t("shopping")}</h1>
      <WeekBar week={week} onChange={setWeek} />
      <AddItem week={week} />
      <Loaded query={query}>{(list) => <Lines list={list} week={week} />}</Loaded>
    </main>
  );
}

function AddItem({ week }: { week: string }) {
  const { t } = useText();
  const [name, setName] = useState("");
  const add = useSend(() => call("shopping/extra", "POST", { week, name: name.trim() }), () => setName(""));
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (name.trim()) add.mutate();
      }}
    >
      <div className="row" style={{ gap: 8 }}>
        <input id="extra" className="field grow" maxLength={120} placeholder={t("add_item")} aria-label={t("add_item")} value={name} onChange={(e) => setName(e.target.value)} />
        <button className="icon on" style={{ width: 56, height: 56 }} aria-label={t("add_stock")} disabled={!name.trim() || add.isPending}>
          <Icon name="add" />
        </button>
      </div>
      <Problem error={add.error} />
    </form>
  );
}

function Lines({ list, week }: { list: List; week: string }) {
  const text = useText();
  const { t } = text;
  const toast = useToast();
  // Ticks show at once; the server follows.
  const [ticks, setTicks] = useState<Record<string, boolean>>({});
  const tick = useSend(
    (line: { key: string; ticked: boolean }) => call("shopping/tick", "POST", { week, ...line }),
  );
  const bought = useSend(
    () => call<{ count: number }>("shopping/bought", "POST", { week }),
    ({ count }) => {
      setTicks({});
      toast(t("added_n", count));
    },
  );
  const drop = useSend((id: number) => call(`shopping/extra/${id}`, "DELETE"));
  const isTicked = (line: Line) => ticks[`${week}/${line.key}`] ?? line.ticked;
  const count = list.items.filter(isTicked).length;

  const copy = async () => {
    const lines = AISLES.flatMap((aisle) => list.items.filter((l) => l.aisle === aisle && !isTicked(l)));
    try {
      await navigator.clipboard.writeText(lines.map((l) => `${capital(l.name)}, ${amount(text, l.qty, l.unit, l.key)}`).join("\n"));
      toast(t("copied"));
    } catch {
      toast(t("err_unknown"));
    }
  };

  return (
    <>
      {!list.items.length && <Empty icon="shopping_basket" title={t("list_empty")} text={t("list_empty_text")} />}
      {AISLES.map((aisle) => {
        const lines = list.items.filter((l) => l.aisle === aisle);
        if (!lines.length) return null;
        return (
          <section className="aisle" key={aisle}>
            <h3>{t(`aisle_${aisle}` as Key)}</h3>
            <div className="stack">
              {lines.map((line) => (
                <div className="row" style={{ padding: 0, gap: 0 }} key={line.key}>
                  <label className={`line grow ${isTicked(line) ? "off" : ""}`} style={{ padding: "10px 16px", minHeight: 60 }}>
                    <input
                      type="checkbox"
                      id={`tick-${line.key}`}
                      checked={isTicked(line)}
                      onChange={(e) => {
                        setTicks({ ...ticks, [`${week}/${line.key}`]: e.target.checked });
                        tick.mutate({ key: line.key, ticked: e.target.checked });
                      }}
                    />
                    <span className="grow">
                      <span className="name">{capital(line.name)}</span>
                      <small style={{ display: "block" }}>{line.recipes.join(", ")}</small>
                    </span>
                    <span style={{ textAlign: "right" }}>
                      <span className="num">{amount(text, line.qty, line.unit, line.key)}</span>
                      {line.have > 0 && (
                        <small className="num" style={{ display: "block", fontWeight: 400 }}>
                          {amount(text, line.have, line.unit, line.key)} {t("have")}
                        </small>
                      )}
                    </span>
                  </label>
                  {line.extra_id && (
                    <IconButton icon="close" label={`${t("delete")}: ${line.name}`} onClick={() => drop.mutate(line.extra_id!)} />
                  )}
                </div>
              ))}
            </div>
          </section>
        );
      })}
      <Problem error={tick.error ?? bought.error ?? drop.error} />
      {!!list.items.length && (
        <div className="actions">
          {count > 0 && (
            <button className="btn main" disabled={bought.isPending || tick.isPending} onClick={() => bought.mutate()}>
              <Icon name="kitchen" />
              {t("to_inventory", count)}
            </button>
          )}
          <button className="btn" onClick={copy}>
            <Icon name="content_copy" />
            {t("copy_list")}
          </button>
        </div>
      )}
      <Quiet title={t("check_have")} lines={list.check} />
      <Quiet title={t("covered")} lines={list.covered} />
    </>
  );
}

function Quiet({ title, lines }: { title: string; lines: Line[] }) {
  const text = useText();
  if (!lines.length) return null;
  return (
    <section className="aisle">
      <h3>{title}</h3>
      <div className="stack">
        {lines.map((line) => (
          <div className="line" key={line.key}>
            <span className="grow">
              {capital(line.name)}
              <small style={{ display: "block" }}>{line.recipes.join(", ")}</small>
            </span>
            {line.need > 0 && (
              <small className="num">
                {amount(text, line.need, line.unit, line.key)} {text.t("need")}
              </small>
            )}
          </div>
        ))}
      </div>
    </section>
  );
}
