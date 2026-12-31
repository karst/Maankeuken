import { QueryClientProvider } from "@tanstack/react-query";
import { type FormEvent, useEffect, useMemo, useState } from "react";
import { BrowserRouter, NavLink, Navigate, Route, Routes, useLocation } from "react-router";
import { type ApiError, call, queries, type Status, useGet } from "./api";
import { type Lang, TextContext, translator, useText } from "./i18n";
import { Icon, type IconName } from "./icons";
import { Accounts } from "./pages/Accounts";
import { Everyone } from "./pages/Everyone";
import { Inventory } from "./pages/Inventory";
import { Plan } from "./pages/Plan";
import { EditRecipe } from "./pages/EditRecipe";
import { RecipePage } from "./pages/Recipe";
import { Recipes } from "./pages/Recipes";
import { SettingsPage } from "./pages/Settings";
import { Shopping } from "./pages/Shopping";
import { Group, Loading, Problem, Toasts } from "./ui";

export function App() {
  return (
    <QueryClientProvider client={queries}>
      <Gate />
    </QueryClientProvider>
  );
}

function Gate() {
  const status = useGet<Status>("auth/status");
  const [chosen, setChosen] = useState<Lang | null>(null);
  const lang = status.data?.user ? status.data.language : (chosen ?? status.data?.language ?? "nl");
  const text = useMemo(() => translator(lang), [lang]);
  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);
  return (
    <TextContext.Provider value={text}>
      {!status.data ? (
        <main>{status.error ? <Problem error={status.error as ApiError} /> : <Loading />}</main>
      ) : status.data.user ? (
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

type DoorView = "login" | "register" | "sent";

function Door(props: { status: Status; lang: Lang; onLang: (lang: Lang) => void }) {
  const { t } = useText();
  const isNew = !props.status.is_set_up;
  const [view, setView] = useState<DoorView>("login");
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const choosing = isNew || view === "register"; // a new password, not an existing one
  const go = (next: DoorView) => {
    setView(next);
    setPassword("");
    setError(null);
  };
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const path = isNew ? "auth/setup" : view === "register" ? "auth/register" : "auth/login";
    try {
      await call(path, "POST", { name, password, ...(choosing && { language: props.lang }) });
      if (!isNew && view === "register") go("sent");
      else await queries.invalidateQueries();
    } catch (problem) {
      setError(problem as ApiError);
    }
    setBusy(false);
  };

  // The login cookie only exists over https; without this you would silently end up here again.
  if (!window.isSecureContext) {
    return (
      <div className="door">
        <div className="in">
          <img src="/icon.svg" alt="" />
          <h1>{t("not_https")}</h1>
          <p>{t("not_https_text")}</p>
          <a className="btn main wide" href={window.location.href.replace(/^http:/, "https:")}>
            {t("open_https")}
          </a>
        </div>
      </div>
    );
  }
  if (view === "sent") {
    return (
      <div className="door">
        <div className="in">
          <img src="/icon.svg" alt="" />
          <h1>{t("request_sent")}</h1>
          <p>{t("request_sent_text")}</p>
          <button className="btn main wide" onClick={() => go("login")}>
            {t("to_log_in")}
          </button>
        </div>
      </div>
    );
  }
  return (
    <div className="door">
      <form className="in" onSubmit={submit}>
        <img src="/icon.svg" alt="" />
        <h1>{t(view === "register" ? "new_account" : "welcome")}</h1>
        {choosing && (
          <>
            <p>{t(isNew ? "welcome_text" : "new_account_text")}</p>
            <Group<Lang>
              label={t("language")}
              value={props.lang}
              onChange={props.onLang}
              options={[{ value: "nl", label: "Nederlands" }, { value: "en", label: "English" }]}
            />
          </>
        )}
        <label className="f">
          {t(choosing ? "your_name" : "name")}
          <input
            id="name"
            className="field"
            required
            maxLength={40}
            autoComplete="username"
            autoCapitalize="words"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </label>
        <label className="f">
          {t("password")}
          <input
            id="password"
            className="field"
            type="password"
            required
            minLength={choosing ? 10 : 1}
            autoComplete={choosing ? "new-password" : "current-password"}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        <Problem error={error} />
        <button className="btn main wide" disabled={busy}>
          {t(isNew ? "start" : view === "register" ? "send_request" : "log_in")}
        </button>
        {!isNew && (
          <button type="button" className="btn wide" onClick={() => go(view === "login" ? "register" : "login")}>
            {t(view === "login" ? "new_account" : "have_account")}
          </button>
        )}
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
        <Route path="/everyone" element={<Everyone />} />
        <Route path="/accounts" element={<Accounts />} />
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
                (to === "/" ? /^\/($|recipes|everyone)/.test(pathname) : isActive) ? "active" : ""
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
