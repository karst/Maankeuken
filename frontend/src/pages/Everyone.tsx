import { useState } from "react";
import { Link } from "react-router";
import { type Category, call, type SharedRecipe, useGet, useSend } from "../api";
import { useText } from "../i18n";
import { Icon } from "../icons";
import { CATEGORIES, categoryName, Empty, IconButton, Loaded, Problem, useToast } from "../ui";
import { RecipesTop } from "./Recipes";

export function Everyone() {
  const { t } = useText();
  const recipes = useGet<SharedRecipe[]>("recipes/everyone");
  return (
    <main className="narrow">
      <RecipesTop here="/everyone" />
      <Loaded query={recipes}>
        {(all) =>
          all.length ? (
            <Drawers recipes={all} />
          ) : (
            <Empty icon="group" title={t("empty_recipes")} text={t("empty_everyone_text")} />
          )
        }
      </Loaded>
    </main>
  );
}

/** Which drawers are open, remembered while the app is: you go back and forth between recipes. */
let lastOpen: Category[] = [];

function Drawers({ recipes }: { recipes: SharedRecipe[] }) {
  const text = useText();
  const { t } = text;
  const toast = useToast();
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(lastOpen);
  const add = useSend((id: number) => call(`book/${id}`, "PUT"), () => toast(t("added_to_book")));
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  const found = recipes.filter((r) => {
    const all = [r.title, ...r.foods].join(" ").toLowerCase();
    return words.every((w) => all.includes(w));
  });
  const toggle = (category: Category) => {
    lastOpen = open.includes(category) ? open.filter((c) => c !== category) : [...open, category];
    setOpen(lastOpen);
  };

  return (
    <>
      <div className="search">
        <Icon name="search" />
        <input
          id="search-everyone" type="search" className="field" placeholder={t("search")} aria-label={t("search")}
          value={query} onChange={(e) => setQuery(e.target.value)}
        />
      </div>
      <Problem error={add.error} />
      {!found.length && <Empty icon="search" title={t("no_match")} text={t("no_match_text")} />}
      <div className="drawers">
        {(Object.keys(CATEGORIES) as Category[]).map((category) => {
          const rows = found.filter((r) => r.category === category);
          if (!rows.length) return null;
          const isOpen = words.length > 0 || open.includes(category); // searching opens every drawer
          return (
            <section key={category} className={`drawer c-${category}`}>
              <h2>
                <button aria-expanded={isOpen} aria-controls={`drawer-${category}`} onClick={() => toggle(category)}>
                  <span className="badge">
                    <Icon name={CATEGORIES[category].icon} />
                  </span>
                  <span className="grow">{categoryName(text, category)}</span>
                  <span className="num">{rows.length}</span>
                  <Icon name="chevron_right" className="turn" />
                </button>
              </h2>
              <div id={`drawer-${category}`} className={`slide ${isOpen ? "open" : ""}`}>
                <ul>
                  {rows.map((r) => (
                    <li key={r.id} className={r.in_book ? "mine" : ""}>
                      <Link to={`/recipes/${r.id}`}>
                        <b>{r.title}</b>
                        <small>
                          {[
                            r.in_book && t("in_my_book"),
                            r.minutes && `${r.minutes} ${t("min")}`,
                            r.added_by && t("added_by", r.added_by),
                          ]
                            .filter(Boolean)
                            .join(" · ")}
                        </small>
                      </Link>
                      {r.in_book ? (
                        <span className="icon" aria-hidden="true">
                          <Icon name="check" />
                        </span>
                      ) : (
                        <IconButton
                          icon="add" className="tonal" label={`${t("to_my_book")}: ${r.title}`}
                          onClick={() => add.mutate(r.id)}
                        />
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            </section>
          );
        })}
      </div>
    </>
  );
}
