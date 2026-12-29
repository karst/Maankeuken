import { useState } from "react";
import { call, type Leftover, useGet, useSend } from "../api";
import { useText } from "../i18n";
import { amount, capital, Loaded, NumberField, Problem, Sheet, useToast } from "../ui";

type Props = {
  recipe: { id: number; title: string }; servings: number; batch?: number; onClose: () => void;
};

/** After cooking: asks what is left of the ingredients that were in stock. */
export function DoneSheet(props: Props) {
  const { t } = useText();
  const query = useGet<Leftover[]>(`recipes/${props.recipe.id}/leftovers?servings=${props.servings}`);
  return (
    <Sheet title={t("left_title")} onClose={props.onClose}>
      <p>
        <b>{props.recipe.title}</b>, {props.servings} {t(props.servings === 1 ? "serving" : "servings")}
      </p>
      <Loaded query={query}>{(items) => <Form {...props} items={items} />}</Loaded>
    </Sheet>
  );
}

function Form(props: Props & { items: Leftover[] }) {
  const text = useText();
  const { t } = text;
  const toast = useToast();
  // Fixed at opening: loading again in the background must not undo what was typed.
  const [items] = useState(props.items);
  const [left, setLeft] = useState(() => Object.fromEntries(items.map((i) => [i.id, i.left])));
  const save = useSend(
    () =>
      call(`recipes/${props.recipe.id}/done`, "POST", {
        servings: props.servings,
        batch_id: props.batch ?? null,
        left: items.map((i) => ({ id: i.id, qty: left[i.id] })),
      }),
    () => {
      toast(t("finished"));
      props.onClose();
    },
  );
  return (
    <>
      <p>{t(items.length ? "left_help" : "left_none")}</p>
      <div className="stack">
        {items.map((i) => (
          <div className="line" key={i.id} style={{ gap: 8 }}>
            <div className="grow">
              <b>{capital(i.name)}</b>
              <small style={{ display: "block" }}>
                {t("had")} {amount(text, i.had, i.unit)}
                {!i.sure && `. ${t("left_unsure")}`}
              </small>
            </div>
            <NumberField label={`${t("left_title")} ${i.name}`} value={left[i.id]} onChange={(v) => setLeft({ ...left, [i.id]: v })} />
            <span style={{ width: "2.6rem" }}>{i.unit === "pcs" ? t("pcs") : i.unit}</span>
            <button className="btn" style={{ padding: "0 12px" }} onClick={() => setLeft({ ...left, [i.id]: 0 })}>
              {t("used_up")}
            </button>
          </div>
        ))}
      </div>
      <Problem error={save.error} />
      <button className="btn main wide" disabled={save.isPending} onClick={() => save.mutate()}>
        {t("finish")}
      </button>
    </>
  );
}
