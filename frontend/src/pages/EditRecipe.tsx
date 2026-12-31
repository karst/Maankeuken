import { type FormEvent, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { type Category, call, type Ingredient, type Recipe, useGet, useSend } from "../api";
import { useText } from "../i18n";
import { Icon } from "../icons";
import { CATEGORIES, categoryName, IconButton, Loaded, Problem, Stepper } from "../ui";

export function EditRecipe() {
  const { id } = useParams();
  const query = useGet<Recipe>(`recipes/${id}`, !!id);
  return (
    <main className="narrow">
      {id ? <Loaded query={query}>{(recipe) => <Form recipe={recipe} />}</Loaded> : <Form />}
    </main>
  );
}

const asLine = (i: Ingredient) =>
  [[i.qty, i.unit, i.name].filter(Boolean).join(" "), i.note].filter(Boolean).join(", ");
const lines = (text: string) => text.split("\n").map((l) => l.trim()).filter(Boolean);

function Form({ recipe }: { recipe?: Recipe }) {
  const text = useText();
  const { t } = text;
  const navigate = useNavigate();
  const [title, setTitle] = useState(recipe?.title ?? "");
  const [category, setCategory] = useState<Category>(recipe?.category ?? "stove");
  const [servings, setServings] = useState(recipe?.servings ?? 2);
  const [minutes, setMinutes] = useState(recipe?.minutes ? String(recipe.minutes) : "");
  const [ingredients, setIngredients] = useState(recipe?.ingredients.map(asLine).join("\n") ?? "");
  const [steps, setSteps] = useState(recipe?.steps.join("\n") ?? "");
  const [notes, setNotes] = useState(recipe?.notes ?? "");
  const [photo, setPhoto] = useState<File | null>(null);

  const save = useSend(
    async () => {
      const body = {
        title, category, servings, notes,
        minutes: parseInt(minutes, 10) || null,
        ingredients: lines(ingredients),
        steps: lines(steps),
      };
      const saved = await call<Recipe>(recipe ? `recipes/${recipe.id}` : "recipes", recipe ? "PUT" : "POST", body);
      if (photo) {
        const form = new FormData();
        form.append("file", photo);
        await call(`recipes/${saved.id}/image`, "POST", form);
      }
      return saved;
    },
    (saved) => navigate(`/recipes/${saved.id}`, { replace: true }),
  );
  const submit = (e: FormEvent) => {
    e.preventDefault();
    save.mutate();
  };

  return (
    <form onSubmit={submit} style={{ display: "grid", gap: 20 }}>
      <div className="top">
        <IconButton icon="arrow_back" className="tonal" label={t("back")} onClick={() => navigate(-1)} />
        <h1 style={{ fontSize: "1.8rem" }}>{t(recipe ? "edit" : "new_recipe")}</h1>
      </div>
      {recipe && !recipe.can_edit && (
        <div className="notice">
          <p>{t("own_version", recipe.added_by ?? t("own_version_someone"))}</p>
        </div>
      )}
      <label className="f">
        {t("title")}
        <input id="title" className="field" required maxLength={160} value={title} onChange={(e) => setTitle(e.target.value)} />
      </label>
      <div className="f" role="group" aria-label={t("category")}>
        <b>{t("category")}</b>
        <div className="row wrap" style={{ gap: 8 }}>
          {(Object.keys(CATEGORIES) as Category[]).map((c) => (
            <button type="button" key={c} className={`chip c-${c}`} aria-pressed={c === category} onClick={() => setCategory(c)}>
              <Icon name={CATEGORIES[c].icon} />
              {categoryName(text, c)}
            </button>
          ))}
        </div>
      </div>
      <div className="row wrap" style={{ gap: 24 }}>
        <div className="row">
          <b>{t("persons")}</b>
          <Stepper value={servings} onChange={setServings} label={t("persons")} />
        </div>
        <label className="row">
          <b>{t("minutes")}</b>
          <input
            id="minutes" className="field" style={{ width: "6rem" }} inputMode="numeric" pattern="[0-9]{0,4}"
            value={minutes} onChange={(e) => setMinutes(e.target.value)}
          />
        </label>
      </div>
      <label className="f">
        {t("ingredients")}
        <small>{t("ingredients_help")}</small>
        <textarea id="ingredients" className="field" rows={8} required value={ingredients} onChange={(e) => setIngredients(e.target.value)} />
      </label>
      <label className="f">
        {t("method")}
        <small>{t("steps_help")}</small>
        <textarea id="steps" className="field" rows={8} value={steps} onChange={(e) => setSteps(e.target.value)} />
      </label>
      <label className="f">
        {t("remarks")}
        <textarea id="notes" className="field" style={{ minHeight: "5rem" }} rows={2} maxLength={2000} value={notes} onChange={(e) => setNotes(e.target.value)} />
      </label>
      <label className="btn">
        <Icon name="photo_camera" />
        <span style={{ overflowWrap: "anywhere" }}>{photo?.name ?? t("change_photo")}</span>
        <input id="photo" type="file" accept="image/*" className="sr" onChange={(e) => setPhoto(e.target.files?.[0] ?? null)} />
      </label>
      <Problem error={save.error} />
      <button className="btn main" disabled={save.isPending}>
        {t("save")}
      </button>
    </form>
  );
}
