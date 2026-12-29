import { useState } from "react";
import { addDays, type Advice, call, type Mode, type Settings, today, useGet, useSend } from "../api";
import { useText } from "../i18n";
import { Icon } from "../icons";
import { Group, Problem, Sheet, Stepper, useToast } from "../ui";

type Planned = { id: number; title: string; advice: Advice };

export function PlanSheet({ recipe, day, onClose }: { recipe: Planned; day?: string; onClose: () => void }) {
  const settings = useGet<Settings>("settings");
  if (!settings.data) return null;
  return <Form recipe={recipe} day={day} household={settings.data.household} onClose={onClose} />;
}

function Form(props: { recipe: Planned; day?: string; household: number; onClose: () => void }) {
  const { t, date } = useText();
  const { advice } = props.recipe;
  const toast = useToast();
  const [mode, setMode] = useState<Mode>("fresh");
  const [cookDay, setCookDay] = useState(props.day ?? today());
  const [offsets, setOffsets] = useState<number[]>([0]); // days after cooking
  const [servings, setServings] = useState(props.household);

  const keepDays = mode === "raw" ? advice.raw_days : advice.cooked_days;
  const freezes = mode === "raw" ? advice.raw_freezer : advice.freezer !== "poor";
  const keep = (n: number) => (n <= keepDays ? "fridge" : freezes ? "freezer" : "too_long");
  const chosen = mode === "fresh" ? [0] : offsets;
  const worst = chosen.map(keep);

  const change = (next: Mode) => {
    setMode(next);
    if (next === "cooked") setOffsets([0, 1, 2].filter((n) => n <= Math.max(1, advice.cooked_days)));
    if (next === "raw") setOffsets([Math.max(1, advice.raw_days)]);
  };
  const save = useSend(
    () =>
      call("plan", "POST", {
        recipe_id: props.recipe.id,
        cook_date: cookDay,
        mode,
        meals: chosen.map((n) => ({ date: addDays(cookDay, n), servings })),
      }),
    () => {
      toast(t("planned"));
      props.onClose();
    },
  );

  return (
    <Sheet title={props.recipe.title} onClose={props.onClose}>
      <Group<Mode>
        label={t("how")}
        value={mode}
        onChange={change}
        options={[
          { value: "fresh", label: t("mode_fresh") },
          { value: "cooked", label: t("mode_cooked") },
          { value: "raw", label: t("mode_raw") },
        ]}
      />
      {mode !== "fresh" && (
        <p>
          <b>{t(`v_${advice.verdict}`)}.</b> {advice.tip}
        </p>
      )}
      <label className="f">
        {t(mode === "raw" ? "prep_day" : "cook_day")}
        <input id="cook-day" type="date" className="field" required value={cookDay} onChange={(e) => e.target.value && setCookDay(e.target.value)} />
      </label>
      {mode !== "fresh" && (
        <div className="f" role="group" aria-label={t("eat_on")}>
          <b>{t("eat_on")}</b>
          <div className="days">
            {[0, 1, 2, 3, 4, 5, 6].map((n) => {
              const on = offsets.includes(n);
              return (
                <button
                  key={n}
                  type="button"
                  aria-pressed={on}
                  aria-label={`${date(addDays(cookDay, n), { weekday: "long", day: "numeric" })}, ${t(`keep_${keep(n)}`)}`}
                  onClick={() => setOffsets(on ? offsets.filter((o) => o !== n) : [...offsets, n].sort())}
                >
                  {date(addDays(cookDay, n), { weekday: "short" })}
                  <b>{date(addDays(cookDay, n), { day: "numeric" })}</b>
                  {keep(n) === "freezer" && <Icon name="ac_unit" />}
                  {keep(n) === "too_long" && <Icon name="warning" />}
                </button>
              );
            })}
          </div>
          {worst.includes("freezer") && <small>{t("warn_freezer")}</small>}
          {worst.includes("too_long") && <span className="bad">{t("warn_too_long")}</span>}
        </div>
      )}
      <div className="row">
        <div className="grow">
          <b>{t(mode === "fresh" ? "persons" : "per_day")}</b>
          {chosen.length > 1 && (
            <small style={{ display: "block" }}>
              {t("total")} {servings * chosen.length} {t("servings")}
            </small>
          )}
        </div>
        <Stepper value={servings} onChange={setServings} label={t("persons")} />
      </div>
      <Problem error={save.error} />
      <button className="btn main wide" disabled={!chosen.length || save.isPending} onClick={() => save.mutate()}>
        {t("plan_it")}
      </button>
    </Sheet>
  );
}
