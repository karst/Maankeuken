import { type ReactNode, useState } from "react";
import { Link } from "react-router";
import { type ApiError, call, queries, type Settings, useGet, useRequests, useSend } from "../api";
import { type Key, type Lang, useText } from "../i18n";
import { Icon } from "../icons";
import { Group, Loaded, Problem, Stepper, TokensLeft, useToast } from "../ui";

export function SettingsPage() {
  const { t } = useText();
  const settings = useGet<Settings>("settings");
  const link = useGet<{ status: string }>("receipts/linked");
  const change = useSend((body: Partial<Settings>) => call("settings", "PATCH", body), (_, body) => {
    if (body.language || body.name) queries.invalidateQueries({ queryKey: ["auth"] });
  });
  const requests = useRequests();
  const logOut = async () => {
    await call("auth/logout", "POST");
    queries.clear();
    window.location.href = "/";
  };
  return (
    <main className="narrow">
      <div className="top">
        <Link className="icon tonal" to="/" aria-label={t("back")}>
          <Icon name="arrow_back" />
        </Link>
        <h1>{t("settings")}</h1>
      </div>
      <Loaded query={settings}>
        {(s) => (
          <>
            {!!s.manager && (
              <Part title={t("accounts")} help={t("accounts_help")}>
                <Link className={`btn ${requests.length ? "main" : ""}`} to="/accounts">
                  <Icon name="group" />
                  {requests.length ? t("requests_n", requests.length) : t("manage")}
                </Link>
              </Part>
            )}
            <NamePart key={s.name} name={s.name} error={change.error} onSave={(name) => change.mutate({ name })} />
            {s.reader && (
              <Part title={t("tokens")} help={t("tokens_help")}>
                <b>
                  <TokensLeft tokens={s.tokens} />
                </b>
              </Part>
            )}
            <Part title={t("language")} help={t("language_help")}>
              <Group<Lang>
                label={t("language")} value={s.language} onChange={(language) => change.mutate({ language })}
                options={[{ value: "nl", label: "Nederlands" }, { value: "en", label: "English" }]}
              />
            </Part>
            <Part title={t("household")} help={t("household_help")}>
              <Stepper label={t("household")} max={20} value={s.household} onChange={(household) => change.mutate({ household })} />
            </Part>
            <Part title={t("fridge_rule")} help={t("fridge_rule_help")}>
              <Group<"nl" | "us">
                label={t("fridge_rule")} value={s.fridge_rule} onChange={(fridge_rule) => change.mutate({ fridge_rule })}
                options={[{ value: "nl", label: t("rule_nl") }, { value: "us", label: t("rule_us") }]}
              />
            </Part>
            {!!s.manager && <Part title={t("ai_reader")} help={s.reader ? t("ai_on", s.reader) : t("ai_off")} />}
            {!!s.manager && link.data && <Part title="Maanbegroting" help={t(`link_${link.data.status}` as Key)} />}
            <PasswordPart name={s.name} />
            <button className="btn" onClick={logOut}>
              {t("log_out")}
            </button>
          </>
        )}
      </Loaded>
    </main>
  );
}

function NamePart(props: { name: string; error: ApiError | null; onSave: (name: string) => void }) {
  const { t } = useText();
  const [name, setName] = useState(props.name);
  return (
    <form
      className="panel"
      onSubmit={(e) => {
        e.preventDefault();
        props.onSave(name.trim());
      }}
    >
      <label className="f">
        {t("your_name")}
        <input id="my-name" className="field" required maxLength={40} value={name} onChange={(e) => setName(e.target.value)} />
      </label>
      <Problem error={props.error} />
      {name.trim() !== props.name && <button className="btn main">{t("save")}</button>}
    </form>
  );
}

function PasswordPart({ name }: { name: string }) {
  const { t } = useText();
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const save = useSend(
    () => call("settings/password", "POST", { current, new: next }),
    () => {
      setOpen(false);
      setCurrent("");
      setNext("");
      toast(t("password_changed"));
    },
  );
  if (!open) {
    return (
      <button className="btn" onClick={() => setOpen(true)}>
        {t("change_password")}
      </button>
    );
  }
  return (
    <form
      className="panel"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <h2>{t("change_password")}</h2>
      <input className="sr" tabIndex={-1} aria-hidden="true" autoComplete="username" readOnly value={name} />
      <label className="f">
        {t("current_password")}
        <input id="current" type="password" className="field" required autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} />
      </label>
      <label className="f">
        {t("new_password")}
        <input id="next" type="password" className="field" required minLength={10} autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} />
        <small>{t("password_help")}</small>
      </label>
      <Problem error={save.error} />
      <button className="btn main" disabled={save.isPending}>
        {t("save")}
      </button>
    </form>
  );
}

function Part(props: { title: string; help: string; children?: ReactNode }) {
  return (
    <section className="panel">
      <div>
        <h2>{props.title}</h2>
        <small>{props.help}</small>
      </div>
      {props.children && <div>{props.children}</div>}
    </section>
  );
}
