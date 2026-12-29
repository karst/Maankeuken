import type { ReactNode } from "react";
import { Link } from "react-router";
import { call, queries, type Settings, useGet, useSend } from "../api";
import { type Key, type Lang, useText } from "../i18n";
import { Icon } from "../icons";
import { Group, Loaded, Problem, Stepper } from "../ui";

export function SettingsPage() {
  const { t } = useText();
  const settings = useGet<Settings>("settings");
  const link = useGet<{ status: string }>("receipts/linked");
  const change = useSend((body: Partial<Settings>) => call("settings", "PATCH", body), (_, body) => {
    if (body.language) queries.invalidateQueries({ queryKey: ["auth"] });
  });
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
            <Part title={t("ai_reader")} help={s.reader ? t("ai_on", s.reader) : t("ai_off")} />
            {link.data && <Part title="Maanbegroting" help={t(`link_${link.data.status}` as Key)} />}
            <Problem error={change.error} />
            <button className="btn" onClick={logOut}>
              {t("log_out")}
            </button>
          </>
        )}
      </Loaded>
    </main>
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
