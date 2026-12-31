import { useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { type Category, call, type RecipeCard, useGet, useRequests, useSend } from "../api";
import { useText } from "../i18n";
import { Icon } from "../icons";
import { AddRecipe } from "../sheets/AddRecipe";
import { CATEGORIES, categoryName, Empty, Group, IconButton, Loaded, Picture } from "../ui";

export function Recipes({ shared }: { shared?: boolean }) {
  const { t } = useText();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const [adding, setAdding] = useState(false);
  const recipes = useGet<RecipeCard[]>("recipes");
  // Android puts the link in "text" for most apps.
  const given = [params.get("url"), params.get("text"), params.get("title")].filter(Boolean).join("\n");

  return (
    <main>
      <RecipesTop here="/" />
      <Loaded query={recipes}>
        {(all) =>
          all.length ? (
            <Browse recipes={all} />
          ) : (
            <Empty icon="menu_book" title={t("empty_recipes")} text={t("empty_recipes_text")} />
          )
        }
      </Loaded>
      <button className="fab" onClick={() => setAdding(true)}>
        <Icon name="add" />
        {t("add_recipe")}
      </button>
      {(adding || shared) && (
        <AddRecipe
          shared={shared ? given : ""}
          jobId={shared ? Number(params.get("job")) : 0}
          onClose={() => {
            setAdding(false);
            if (shared) navigate("/", { replace: true });
          }}
        />
      )}
    </main>
  );
}

/** The title, and the switch between your own book and everyone's recipes. */
export function RecipesTop({ here }: { here: "/" | "/everyone" }) {
  const { t } = useText();
  const navigate = useNavigate();
  const requests = useRequests();
  return (
    <>
      <div className="top">
        <h1>{t("recipes")}</h1>
        <Link className="icon tonal" to="/settings" aria-label={t("settings")}>
          <Icon name="settings" />
        </Link>
      </div>
      {requests.length > 0 && (
        <div className="notice">
          <Icon name="group" />
          <b className="grow">
            {requests.length === 1 ? t("requests_1", requests[0].name) : t("requests_n", requests.length)}
          </b>
          <Link className="btn" to="/accounts">
            {t("review")}
          </Link>
        </div>
      )}
      <Group<"/" | "/everyone">
        label={t("recipes")}
        value={here}
        onChange={(to) => navigate(to)}
        options={[
          { value: "/", label: t("my_book"), icon: "menu_book" },
          { value: "/everyone", label: t("everyone"), icon: "group" },
        ]}
      />
    </>
  );
}

/** Also used to choose a recipe for the planning; then a card selects instead of opens. */
export function Browse(props: { recipes: RecipeCard[]; onChoose?: (recipe: RecipeCard) => void }) {
  const text = useText();
  const { t } = text;
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<Category | "pinned" | null>(null);
  const found = useMemo(() => {
    const words = query.toLowerCase().split(/\s+/).filter(Boolean);
    return props.recipes.filter((r) => {
      if (filter === "pinned" ? !r.pinned : filter && r.category !== filter) return false;
      const all = [r.title, ...r.foods].join(" ").toLowerCase();
      return words.every((w) => all.includes(w));
    });
  }, [props.recipes, query, filter]);

  return (
    <>
      <div className="search">
        <Icon name="search" />
        <input
          id="search"
          type="search"
          className="field"
          placeholder={t("search")}
          aria-label={t("search")}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
      </div>
      <div className="chips">
        <button className="chip" aria-pressed={filter === null} onClick={() => setFilter(null)}>
          {t("all")}
        </button>
        <button className="chip" aria-pressed={filter === "pinned"} onClick={() => setFilter("pinned")}>
          <Icon name="keep" />
          {t("pinned")}
        </button>
        {(Object.keys(CATEGORIES) as Category[]).map((c) => (
          <button key={c} className={`chip c-${c}`} aria-pressed={filter === c} onClick={() => setFilter(filter === c ? null : c)}>
            <Icon name={CATEGORIES[c].icon} />
            {categoryName(text, c)}
          </button>
        ))}
      </div>
      {found.length ? (
        <div className="cards">
          {found.map((r) => (
            <Card key={r.id} recipe={r} onChoose={props.onChoose} />
          ))}
        </div>
      ) : (
        <Empty icon="search" title={t("no_match")} text={t("no_match_text")} />
      )}
    </>
  );
}

function Card({ recipe, onChoose }: { recipe: RecipeCard; onChoose?: (recipe: RecipeCard) => void }) {
  const text = useText();
  const { t } = text;
  const pin = useSend(() => call(`recipes/${recipe.id}`, "PATCH", { pinned: !recipe.pinned }));
  return (
    <article className="card">
      <Link
        to={`/recipes/${recipe.id}`}
        onClick={(e) => {
          if (!onChoose) return;
          e.preventDefault();
          onChoose(recipe);
        }}
      >
        <Picture category={recipe.category} image={recipe.image} />
        <div className="info">
          <h3>{recipe.title}</h3>
          <div className="facts">
            <span>
              <Icon name={CATEGORIES[recipe.category].icon} />
              {categoryName(text, recipe.category)}
            </span>
            {recipe.minutes && (
              <span className="num">
                {recipe.minutes} {t("min")}
              </span>
            )}
          </div>
        </div>
      </Link>
      {!onChoose && (
        <IconButton
          icon={recipe.pinned ? "keep-fill" : "keep"}
          label={`${t(recipe.pinned ? "unpin" : "pin")}: ${recipe.title}`}
          pressed={!!recipe.pinned}
          onClick={() => pin.mutate()}
        />
      )}
    </article>
  );
}
