import { useState } from "react";
import { useNavigate } from "react-router";
import {
  addDays, type Batch, call, type Meal, monday, type Recipe, type RecipeCard, today, useGet, useSend, weekNumber,
} from "../api";
import { useText } from "../i18n";
import { Icon } from "../icons";
import { DoneSheet } from "../sheets/DoneSheet";
import { PlanSheet } from "../sheets/PlanSheet";
import { Empty, IconButton, Loaded, Picture, Problem, Sheet } from "../ui";
import { Browse } from "./Recipes";

export function WeekBar({ week, onChange }: { week: string; onChange: (week: string) => void }) {
  const { t, date } = useText();
  const short = { day: "numeric", month: "short" } as const;
  return (
    <div className="weekbar">
      <IconButton icon="chevron_left" label={t("previous_week")} onClick={() => onChange(addDays(week, -7))} />
      <button className="mid" onClick={() => onChange(monday(today()))}>
        <b>{week === monday(today()) ? t("this_week") : `${t("week")} ${weekNumber(week)}`}</b>
        <small>
          {date(week, short)} – {date(addDays(week, 6), short)}
        </small>
      </button>
      <IconButton icon="chevron_right" label={t("next_week")} onClick={() => onChange(addDays(week, 7))} />
    </div>
  );
}

export function Plan() {
  const { t, date } = useText();
  const [week, setWeek] = useState(monday(today()));
  const [choosing, setChoosing] = useState<string | null>(null);
  const [recipe, setRecipe] = useState<RecipeCard | null>(null);
  const [open, setOpen] = useState<Batch | null>(null);
  const [editing, setEditing] = useState<Batch | null>(null);
  const [finishing, setFinishing] = useState<Batch | null>(null);
  const plan = useGet<Batch[]>(`plan?start=${week}&end=${addDays(week, 6)}`);
  const recipes = useGet<RecipeCard[]>("recipes", choosing !== null);
  const days = [0, 1, 2, 3, 4, 5, 6].map((n) => addDays(week, n));

  return (
    <main className="narrow">
      <h1>{t("planning")}</h1>
      <WeekBar week={week} onChange={setWeek} />
      <Loaded query={plan}>
        {(batches) => (
          <div className="week">
            {days.map((day) => {
              const rows = batches.flatMap((batch) => {
                const meal = batch.meals.find((m) => m.date === day);
                return meal || batch.cook_date === day ? [{ batch, meal }] : [];
              });
              return (
                <section key={day} className={`dayrow ${day === today() ? "today" : day < today() ? "past" : ""}`} aria-label={date(day, { weekday: "long", day: "numeric", month: "long" })}>
                  <div className="date">
                    <span>{date(day, { weekday: "short" })}</span>
                    <b>{date(day, { day: "numeric" })}</b>
                  </div>
                  <div className="meals">
                    {rows.map(({ batch, meal }) => (
                      <MealRow key={batch.id} batch={batch} meal={meal} day={day} onOpen={() => setOpen(batch)} />
                    ))}
                    <button className={`addday ${rows.length ? "slim" : ""}`} onClick={() => setChoosing(day)}>
                      <Icon name="add" />
                      {t("choose_recipe")}
                    </button>
                  </div>
                </section>
              );
            })}
          </div>
        )}
      </Loaded>

      {choosing && !recipe && (
        <Sheet title={t("choose_recipe")} onClose={() => setChoosing(null)}>
          <Loaded query={recipes}>
            {(all) =>
              all.length ? (
                <Browse recipes={all} onChoose={setRecipe} />
              ) : (
                <Empty icon="menu_book" title={t("empty_recipes")} text={t("empty_recipes_text")} />
              )
            }
          </Loaded>
        </Sheet>
      )}
      {choosing && recipe && (
        <PlanSheet
          recipe={recipe}
          day={choosing}
          onClose={() => {
            setRecipe(null);
            setChoosing(null);
          }}
        />
      )}
      {open && (
        <BatchSheet
          batch={open}
          onClose={() => setOpen(null)}
          onEdit={() => {
            setEditing(open);
            setOpen(null);
          }}
          onDone={() => {
            setFinishing(open);
            setOpen(null);
          }}
        />
      )}
      {editing && <EditSheet batch={editing} onClose={() => setEditing(null)} />}
      {finishing && (
        <DoneSheet
          recipe={{ id: finishing.recipe_id, title: finishing.title }}
          servings={total(finishing)}
          batch={finishing.id}
          onClose={() => setFinishing(null)}
        />
      )}
    </main>
  );
}

function EditSheet({ batch, onClose }: { batch: Batch; onClose: () => void }) {
  const recipe = useGet<Recipe>(`recipes/${batch.recipe_id}`);
  if (recipe.data) return <PlanSheet recipe={recipe.data} batch={batch} onClose={onClose} />;
  return (
    <Sheet title={batch.title} onClose={onClose}>
      <Loaded query={recipe}>{() => null}</Loaded>
    </Sheet>
  );
}

const total = (batch: Batch) => batch.meals.reduce((sum, m) => sum + m.servings, 0);

function MealRow(props: { batch: Batch; meal?: Meal; day: string; onOpen: () => void }) {
  const { t } = useText();
  const { batch, meal, day } = props;
  const cooking = batch.cook_date === day;
  const portions = (n: number) => `${n} ${t(n === 1 ? "serving" : "servings")}`;
  let line = "";
  if (batch.mode === "fresh") line = portions(total(batch));
  else if (cooking) line = `${t(batch.mode === "raw" ? "prep_for" : "cook_for")} ${portions(total(batch))}`;
  else if (meal) line = `${batch.mode === "raw" ? `${t("prepped_raw")}, ` : ""}${portions(meal.servings)}`;
  const kept = !cooking && meal ? meal.keep : null;
  return (
    <button className={`meal ${batch.done_at && cooking ? "done" : ""}`} onClick={props.onOpen}>
      <Picture category={batch.category} image={batch.image} thumb />
      <span className="grow">
        <b style={{ display: "block" }}>{batch.title}</b>
        <small>
          {line}
          {kept && kept !== "fridge" && ` · ${t(kept === "freezer" ? "from_freezer" : "keep_too_long")}`}
          {kept === "fridge" && ` · ${t("from_fridge")}`}
        </small>
      </span>
      {batch.done_at && cooking ? (
        <span className="state">
          <Icon name="check" />
        </span>
      ) : (
        kept && (
          <span className={`state ${kept}`}>
            <Icon name={kept === "fridge" ? "kitchen" : kept === "freezer" ? "ac_unit" : "warning"} />
          </span>
        )
      )}
    </button>
  );
}

function BatchSheet(props: { batch: Batch; onClose: () => void; onEdit: () => void; onDone: () => void }) {
  const { t } = useText();
  const { batch, onClose } = props;
  const navigate = useNavigate();
  const remove = useSend(() => call(`plan/${batch.id}`, "DELETE"), onClose);
  return (
    <Sheet title={batch.title} onClose={onClose}>
      {!batch.done_at && (
        <button className="btn main wide" onClick={props.onDone}>
          <Icon name="check" />
          {t("done")}
        </button>
      )}
      {!batch.done_at && (
        <button className="btn" onClick={props.onEdit}>
          <Icon name="edit" />
          {t("edit_plan")}
        </button>
      )}
      <button className="btn" onClick={() => navigate(`/recipes/${batch.recipe_id}`)}>
        <Icon name="menu_book" />
        {t("open_recipe")}
      </button>
      <Problem error={remove.error} />
      <button className="btn danger" disabled={remove.isPending} onClick={() => remove.mutate()}>
        <Icon name="delete" />
        {t("remove_plan")}
      </button>
    </Sheet>
  );
}
