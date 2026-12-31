import { useState } from "react";
import { Link, Navigate } from "react-router";
import { type Account, call, type Period, useGet, useMe, useSend } from "../api";
import { useText } from "../i18n";
import { Icon } from "../icons";
import { Empty, Group, Loaded, NumberField, Problem, Sheet, TokensLeft, useToast } from "../ui";

/** For the manager: who may in, how many tokens they get, and who shares a kitchen. */
export function Accounts() {
  const { t } = useText();
  const me = useMe();
  const accounts = useGet<Account[]>("accounts", !!me?.manager);
  const [open, setOpen] = useState<Account | null>(null);
  if (me && !me.manager) return <Navigate to="/" replace />;
  return (
    <main className="narrow">
      <div className="top">
        <Link className="icon tonal" to="/settings" aria-label={t("back")}>
          <Icon name="arrow_back" />
        </Link>
        <h1>{t("accounts")}</h1>
      </div>
      <Loaded query={accounts}>
        {(all) => (
          <>
            {all.filter((a) => !a.active).map((a) => (
              <Request key={a.id} account={a} />
            ))}
            <div className="stack">
              {all.filter((a) => a.active).map((a) => (
                <button key={a.id} className="line" disabled={!!a.manager} style={{ opacity: 1 }} onClick={() => setOpen(a)}>
                  <span className="grow">
                    <b style={{ display: "block" }}>{a.name}</b>
                    <small style={{ display: "block" }}>{a.manager ? t("manager") : <TokensLeft tokens={a.tokens} />}</small>
                    {a.kitchen_with.length > 0 && (
                      <small style={{ display: "block" }}>
                        {t("kitchen_shared", a.kitchen_with.map((k) => k.name).join(", "))}
                      </small>
                    )}
                  </span>
                  {!a.manager && <Icon name="chevron_right" />}
                </button>
              ))}
            </div>
            {all.length === 1 && <Empty icon="group" title={t("only_you")} text={t("only_you_text")} />}
            {open && <Edit account={open} others={all.filter((a) => a.active && a.id !== open.id)} onClose={() => setOpen(null)} />}
          </>
        )}
      </Loaded>
    </main>
  );
}

function Request({ account }: { account: Account }) {
  const { t } = useText();
  const toast = useToast();
  const approve = useSend(() => call(`accounts/${account.id}`, "PATCH", { active: true }), () => toast(t("approved")));
  const deny = useSend(() => call(`accounts/${account.id}`, "DELETE"));
  const busy = approve.isPending || deny.isPending;
  return (
    <section className="notice" style={{ display: "grid" }}>
      <div>
        <h2>{account.name}</h2>
        <p>{t("wants_in")}</p>
      </div>
      <Problem error={approve.error ?? deny.error} />
      <div className="actions">
        <button className="btn main" disabled={busy} onClick={() => approve.mutate()}>
          <Icon name="check" />
          {t("approve")}
        </button>
        <button className="btn" style={{ minHeight: 56 }} disabled={busy} onClick={() => deny.mutate()}>
          {t("deny")}
        </button>
      </div>
    </section>
  );
}

function Edit({ account, others, onClose }: { account: Account; others: Account[]; onClose: () => void }) {
  const { t } = useText();
  const toast = useToast();
  const [limited, setLimited] = useState(account.tokens.limit !== null);
  const [limit, setLimit] = useState(account.tokens.limit ?? 10);
  const [period, setPeriod] = useState<Period>(account.tokens.period);
  const kitchen = account.kitchen_with[0]?.id ?? 0;
  const [shared, setShared] = useState(kitchen);
  const [password, setPassword] = useState("");
  const [deleting, setDeleting] = useState(false);
  const save = useSend(
    () =>
      call(`accounts/${account.id}`, "PATCH", {
        token_limit: limited ? limit : null,
        token_period: period,
        ...(shared !== kitchen && { kitchen_with: shared || null }),
        ...(password && { password }),
      }),
    () => {
      toast(t("saved"));
      onClose();
    },
  );
  const remove = useSend(() => call(`accounts/${account.id}`, "DELETE"), onClose);
  // One choice for each kitchen, however many people share it.
  const kitchens = others.filter((o) => o.id === shared || !o.kitchen_with.some((k) => k.id < o.id && k.id !== account.id));

  if (deleting) {
    return (
      <Sheet title={t("delete_account")} onClose={onClose}>
        <p>{t("delete_account_sure", account.name)}</p>
        <Problem error={remove.error} />
        <div className="actions">
          <button className="btn" onClick={() => setDeleting(false)}>
            {t("cancel")}
          </button>
          <button className="btn danger" disabled={remove.isPending} onClick={() => remove.mutate()}>
            {t("delete")}
          </button>
        </div>
      </Sheet>
    );
  }
  return (
    <Sheet title={account.name} onClose={onClose}>
      <form
        style={{ display: "grid", gap: 20 }}
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <div className="f" style={{ gap: 12 }}>
          <b>{t("tokens")}</b>
          <Group<"no" | "yes">
            label={t("tokens")} value={limited ? "yes" : "no"} onChange={(v) => setLimited(v === "yes")}
            options={[{ value: "no", label: t("unlimited") }, { value: "yes", label: t("limited") }]}
          />
          {limited && (
            <>
              <Group<Period>
                label={t("tokens")} value={period} onChange={setPeriod}
                options={[
                  { value: "day", label: t("per_day_t") },
                  { value: "week", label: t("per_week_t") },
                  { value: "month", label: t("per_month_t") },
                ]}
              />
              <div className="row">
                <span className="grow">{t("how_many")}</span>
                <NumberField id="limit" label={t("how_many")} value={limit} onChange={(v) => setLimit(Math.min(Math.round(v), 100_000))} />
              </div>
            </>
          )}
          <small>{t("tokens_help")}</small>
        </div>
        <label className="f">
          {t("kitchen")}
          <select id="kitchen" className="field" value={shared} onChange={(e) => setShared(Number(e.target.value))}>
            <option value={0}>{t("kitchen_own")}</option>
            {kitchens.map((o) => (
              <option key={o.id} value={o.id}>
                {t("kitchen_shared", [o.name, ...o.kitchen_with.filter((k) => k.id !== account.id).map((k) => k.name)].join(", "))}
              </option>
            ))}
          </select>
          <small>{t("kitchen_help")}</small>
        </label>
        <label className="f">
          {t("forgot_password")}
          <input id="reset" type="password" className="field" minLength={10} autoComplete="new-password" value={password} placeholder={t("new_password")} onChange={(e) => setPassword(e.target.value)} />
          <small>{t("password_help")}</small>
        </label>
        <Problem error={save.error} />
        <button className="btn main wide" disabled={save.isPending}>
          {t("save")}
        </button>
      </form>
      <button className="btn danger" onClick={() => setDeleting(true)}>
        <Icon name="delete" />
        {t("delete_account")}
      </button>
    </Sheet>
  );
}
