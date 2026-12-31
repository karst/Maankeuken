import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { type Advice, call, type Recipe, useGet, useSend } from "../api";
import { type Key, useText } from "../i18n";
import { Icon } from "../icons";
import { DoneSheet } from "../sheets/DoneSheet";
import { PlanSheet } from "../sheets/PlanSheet";
import {
  CATEGORIES, categoryName, IconButton, ingredientAmount, Loaded, Picture, Problem, Sheet, Stepper,
  useToast,
} from "../ui";

export function RecipePage() {
  const { id } = useParams();
  const query = useGet<Recipe>(`recipes/${id}`);
  return (
    <main>
      <Loaded query={query}>{(recipe) => <Show recipe={recipe} />}</Loaded>
    </main>
  );
}

function Show({ recipe }: { recipe: Recipe }) {
  const text = useText();
  const { t } = text;
  const navigate = useNavigate();
  const [servings, setServings] = useState(recipe.servings);
  const [sheet, setSheet] = useState<"plan" | "done" | "delete" | null>(null);
  const [ticked, setTicked] = useState<number[]>([]);
  const flag = useSend((flags: object) => call(`recipes/${recipe.id}`, "PATCH", flags));
  const toast = useToast();
  const leave = () => navigate("/", { replace: true });
  const add = useSend(() => call(`book/${recipe.id}`, "PUT"), () => toast(t("added_to_book")));
  const take = useSend(() => call(`book/${recipe.id}`, "DELETE"), leave);
  const remove = useSend(() => call(`recipes/${recipe.id}`, "DELETE"), leave);
  const factor = servings / recipe.servings;
  const link = recipe.source_url?.match(/^https?:\/\//) ? recipe.source_url : null;

  return (
    <>
      <div className="top">
        <Link className="icon tonal" to="/" aria-label={t("back")}>
          <Icon name="arrow_back" />
        </Link>
        <span className="grow" />
        <IconButton
          icon={recipe.pinned ? "keep-fill" : "keep"}
          className="tonal"
          label={t(recipe.pinned ? "unpin" : "pin")}
          pressed={!!recipe.pinned}
          onClick={() => flag.mutate({ pinned: !recipe.pinned })}
        />
        <Link className="icon tonal" to={`/recipes/${recipe.id}/edit`} aria-label={t("edit")}>
          <Icon name="edit" />
        </Link>
        {(recipe.in_book || recipe.can_edit) && (
          <IconButton icon="delete" className="tonal" label={t("remove_recipe")} onClick={() => setSheet("delete")} />
        )}
      </div>

      <section className={`hero c-${recipe.category} ${recipe.image ? "" : "plain"}`}>
        <Picture category={recipe.category} image={recipe.image} />
        <div className="words">
          <h1>{recipe.title}</h1>
          <div className="facts">
            <span>
              <Icon name={CATEGORIES[recipe.category].icon} />
              {categoryName(text, recipe.category)}
            </span>
            {recipe.minutes && (
              <span className="num">
                <Icon name="timer" />
                {recipe.minutes} {t("min")}
              </span>
            )}
            {link && (
              <a href={link} target="_blank" rel="noreferrer" style={{ color: "inherit" }}>
                {new URL(link).hostname.replace(/^www\./, "")}
              </a>
            )}
            {recipe.added_by && <span>{t("added_by", recipe.added_by)}</span>}
          </div>
        </div>
      </section>

      {(!!recipe.needs_check || recipe.notes) && (
        <div className="notice">
          <div className="grow">
            {!!recipe.needs_check && (
              <>
                <h3>{t("check_title")}</h3>
                <p>{t("check_text")}</p>
              </>
            )}
            {recipe.notes && <p style={{ whiteSpace: "pre-line" }}>{recipe.notes}</p>}
          </div>
          {!!recipe.needs_check && recipe.can_edit && (
            <button className="btn" onClick={() => flag.mutate({ needs_check: false })}>
              {t("check_ok")}
            </button>
          )}
        </div>
      )}

      {!recipe.in_book && (
        <button className="btn main wide" disabled={add.isPending} onClick={() => add.mutate()}>
          <Icon name="add" />
          {t("to_my_book")}
        </button>
      )}
      <Problem error={add.error ?? flag.error} />
      <div className="actions">
        <button className={`btn ${recipe.in_book ? "main" : ""}`} style={{ minHeight: 56 }} onClick={() => setSheet("plan")}>
          <Icon name="calendar_month" />
          {t("plan_it")}
        </button>
        <button className="btn" style={{ minHeight: 56 }} onClick={() => setSheet("done")}>
          <Icon name="check" />
          {t("done")}
        </button>
      </div>

      <div className="two">
        <section className="panel">
          <div className="row wrap">
            <h2 className="grow">{t("ingredients")}</h2>
            <Stepper value={servings} onChange={setServings} label={t("persons")} />
          </div>
          <ul className="ings">
            {recipe.ingredients.map((item, i) => (
              <li key={i}>
                <span className="num">{ingredientAmount(text, item.qty && item.qty * factor, item.unit)}</span>
                <span>
                  {item.name}
                  {item.note && <small style={{ display: "block" }}>{item.note}</small>}
                </span>
              </li>
            ))}
          </ul>
        </section>
        <div style={{ display: "grid", gap: 20 }}>
          <section className="panel">
            <h2>{t("method")}</h2>
            <ol className="steps">
              {recipe.steps.map((step, i) => (
                <li key={i}>
                  <button
                    aria-pressed={ticked.includes(i)}
                    onClick={() => setTicked(ticked.includes(i) ? ticked.filter((n) => n !== i) : [...ticked, i])}
                  >
                    <span>{step}</span>
                  </button>
                </li>
              ))}
            </ol>
          </section>
          <MealPrep advice={recipe.advice} />
        </div>
      </div>

      {sheet === "plan" && <PlanSheet recipe={recipe} onClose={() => setSheet(null)} />}
      {sheet === "done" && <DoneSheet recipe={recipe} servings={servings} onClose={() => setSheet(null)} />}
      {sheet === "delete" && (
        <Sheet title={t("remove_recipe")} onClose={() => setSheet(null)}>
          {recipe.in_book && (
            <>
              <p>{t("from_my_book_help")}</p>
              <button className="btn main wide" disabled={take.isPending} onClick={() => take.mutate()}>
                {t("from_my_book")}
              </button>
            </>
          )}
          {recipe.can_edit && (
            <>
              <p>{t("delete_recipe_sure")}</p>
              <button className="btn danger" disabled={remove.isPending} onClick={() => remove.mutate()}>
                <Icon name="delete" />
                {t("for_everyone")}
              </button>
            </>
          )}
          <Problem error={take.error ?? remove.error} />
        </Sheet>
      )}
    </>
  );
}

function MealPrep({ advice }: { advice: Advice }) {
  const { t } = useText();
  const days = (n: number) => (n ? `${n} ${t(n === 1 ? "day" : "days")}` : t("same_day"));
  const [verdict, freezer] = [advice.verdict, advice.freezer_months];
  return (
    <section className={`prep ${verdict}`}>
      <div style={{ display: "grid", gap: 8 }}>
        <h3>{t("meal_prep")}</h3>
        <h2>{t(`v_${verdict}`)}</h2>
        {advice.tip && <p>{advice.tip}</p>}
      </div>
      {advice.reheat_in && (
        <div className="row wrap">
          <div className="dots" aria-hidden="true">
            {[1, 2, 3, 4, 5].map((n) => (
              <i key={n} className={n <= advice.score ? "on" : ""} />
            ))}
          </div>
          <span>
            {t("reheating")}: <b>{t(`score_${advice.score}`)}</b>
          </span>
        </div>
      )}
      <div className="keeps">
        <div>
          <span>{advice.reheat_in ? t("cooked_fridge") : t("keep_fridge").replace(/^./, (c) => c.toUpperCase())}</span>
          <b>{days(advice.cooked_days)}</b>
        </div>
        <div>
          <span>
            {t("raw_fridge")}
            {advice.raw_limit && advice.raw_days > 0 && (
              <small style={{ display: "block" }}>
                {t("because_of")} {advice.raw_limit}
              </small>
            )}
          </span>
          <b>{days(advice.raw_days)}</b>
        </div>
        <div>
          <span>{advice.reheat_in ? t("cooked_freezer") : t("keep_freezer").replace(/^./, (c) => c.toUpperCase())}</span>
          <b>{freezer ? `${freezer} ${t("months")}` : t("not_suitable")}</b>
        </div>
      </div>
      <ul>
        {advice.reheat_in && (
          <li>
            {t("reheat_in")} {t(`in_${advice.reheat_in}`)}.
          </li>
        )}
        {advice.reasons.map((reason) => (
          <li key={reason}>{t(`r_${reason}` as Key)}</li>
        ))}
        {advice.raw_freezer && <li>{t("raw_freezer")}</li>}
      </ul>
      <small>{t("storage_source")}</small>
    </section>
  );
}
