import { QueryClientProvider } from "@tanstack/react-query";
import { type FormEvent, useEffect, useMemo, useState } from "react";
import { BrowserRouter, NavLink, Navigate, Route, Routes, useLocation } from "react-router";
import { type ApiError, call, queries, useGet } from "./api";
import { type Lang, TextContext, translator, useText } from "./i18n";
import { Icon, type IconName } from "./icons";
import { Inventory } from "./pages/Inventory";
import { Plan } from "./pages/Plan";
import { EditRecipe } from "./pages/EditRecipe";
import { RecipePage } from "./pages/Recipe";
import { Recipes } from "./pages/Recipes";
import { SettingsPage } from "./pages/Settings";
import { Shopping } from "./pages/Shopping";
import { Group, Loading, Problem, Toasts } from "./ui";

type Status = { is_set_up: boolean; logged_in: boolean; language: Lang };

export function App() {
  return (
    <QueryClientProvider client={queries}>
      <Gate />
    </QueryClientProvider>
  );
}

function Gate() {
  const status = useGet<Status>("auth/status");
  const [chosen, setChosen] = useState<Lang>(navigator.language.startsWith("nl") ? "nl" : "en");
  const lang = status.data?.is_set_up ? status.data.language : chosen;
  const text = useMemo(() => translator(lang), [lang]);
  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);
  return (
    <TextContext.Provider value={text}>
      {!status.data ? (
        <main>{status.error ? <Problem error={status.error as ApiError} /> : <Loading />}</main>
      ) : status.data.logged_in ? (
        <Toasts>
          <BrowserRouter>
            <Pages />
          </BrowserRouter>
        </Toasts>
      ) : (
        <Door status={status.data} lang={lang} onLang={setChosen} />
      )}
    </TextContext.Provider>
  );
}

function Door(props: { status: Status; lang: Lang; onLang: (lang: Lang) => void }) {
  const { t } = useText();
  const isNew = !props.status.is_set_up;
  const [password, setPassword] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await call(isNew ? "auth/setup" : "auth/login", "POST", isNew ? { password, language: props.lang } : { password });
      await queries.invalidateQueries();
    } catch (problem) {
      setError(problem as ApiError);
    }
    setBusy(false);
  };
  return (
    <div className="door">
      <form onSubmit={submit}>
        <img src="/icon.svg" alt="" />
        <h1>{t("welcome")}</h1>
        {isNew && (
          <>
            <p>{t("welcome_text")}</p>
            <Group<Lang>
              label={t("language")}
              value={props.lang}
              onChange={props.onLang}
              options={[{ value: "nl", label: "Nederlands" }, { value: "en", label: "English" }]}
            />
          </>
        )}
        <label className="f">
          {t("password")}
          <input
            id="password"
            className="field"
            type="password"
            required
            minLength={isNew ? 10 : 1}
            autoComplete={isNew ? "new-password" : "current-password"}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        <Problem error={error} />
        <button className="btn main wide" disabled={busy}>
          {t(isNew ? "start" : "log_in")}
        </button>
      </form>
    </div>
  );
}

const TABS: [string, "recipes" | "planning" | "shopping" | "inventory", IconName][] = [
  ["/", "recipes", "menu_book"],
  ["/plan", "planning", "calendar_month"],
  ["/shopping", "shopping", "shopping_basket"],
  ["/inventory", "inventory", "kitchen"],
];

function Pages() {
  const { t } = useText();
  const { pathname } = useLocation();
  useEffect(() => {
    // In braces: some browsers return a promise here, which React would take for a clean-up.
    window.scrollTo(0, 0);
  }, [pathname]);
  return (
    <>
      <Routes>
        <Route path="/" element={<Recipes />} />
        <Route path="/share" element={<Recipes shared />} />
        <Route path="/recipes/new" element={<EditRecipe />} />
        <Route path="/recipes/:id" element={<RecipePage key={pathname} />} />
        <Route path="/recipes/:id/edit" element={<EditRecipe />} />
        <Route path="/plan" element={<Plan />} />
        <Route path="/shopping" element={<Shopping />} />
        <Route path="/inventory" element={<Inventory />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
      <div className="nav">
        <nav>
          {TABS.map(([to, name, icon]) => (
            <NavLink
              key={to}
              to={to}
              end={to !== "/"}
              className={({ isActive }) =>
                (to === "/" ? pathname === "/" || pathname.startsWith("/recipes") : isActive) ? "active" : ""
              }
            >
              <Icon name={icon} />
              {t(name)}
            </NavLink>
          ))}
        </nav>
      </div>
    </>
  );
}
