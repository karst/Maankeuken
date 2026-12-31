import { useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { ApiError, call, type ImportJob, queries, type Settings, useGet } from "../api";
import { useText } from "../i18n";
import { Icon } from "../icons";
import { Group, Problem, Sheet, TokensLeft } from "../ui";

type Way = "link" | "photo" | "text";
const LINK = /https?:\/\/\S+/;

type Props = {
  shared: string;
  jobId: number; // an import that the Android app already started, or 0
  onClose: () => void;
};

export function AddRecipe({ shared, jobId, onClose }: Props) {
  const { t } = useText();
  const navigate = useNavigate();
  const sharedLink = shared.match(LINK)?.[0] ?? "";
  const [way, setWay] = useState<Way>(shared && !sharedLink ? "text" : "link");
  const [link, setLink] = useState(sharedLink);
  const [text, setText] = useState(sharedLink ? "" : shared);
  const [photos, setPhotos] = useState<File[]>([]);
  const [job, setJob] = useState<ImportJob | null>(
    jobId ? { id: jobId, status: "working", step: "waiting", error: null, recipe_id: null } : null,
  );
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const settings = useGet<Settings>("settings").data;
  const aiOff = settings?.reader === null;

  const start = async () => {
    setError(null);
    setBusy(true);
    try {
      if (way === "photo") {
        const form = new FormData();
        for (const photo of photos) form.append("files", photo);
        setJob(await call<ImportJob>("imports/photos", "POST", form));
      } else {
        // Share buttons often copy a sentence with the link somewhere in it.
        const address = link.match(LINK)?.[0] ?? link;
        setJob(await call<ImportJob>("imports", "POST", way === "link" ? { link: address } : { text }));
      }
    } catch (problem) {
      setError(problem as ApiError);
    }
    setBusy(false);
  };

  useEffect(() => {
    if (job?.status !== "working") return;
    const timer = setTimeout(async () => {
      try {
        setJob(await call<ImportJob>(`imports/${job.id}`));
      } catch {
        setJob({ ...job }); // the connection may come back
      }
    }, 1200);
    return () => clearTimeout(timer);
  }, [job]);

  useEffect(() => {
    if (job?.status === "done" && job.recipe_id) {
      queries.invalidateQueries();
      onClose();
      navigate(`/recipes/${job.recipe_id}`);
    }
    if (job?.status === "failed") {
      setError(new ApiError(job.error ?? "unknown", 0));
      setJob(null);
    }
  }, [job, navigate, onClose]);

  if (job) {
    return (
      <Sheet title={t("add_recipe")} onClose={onClose}>
        <div className="empty" role="status">
          <div className="loader" />
          <h2>{t(`step_${job.step}`)}</h2>
          <p>{t("import_close")}</p>
        </div>
      </Sheet>
    );
  }
  const ready = way === "link" ? link.trim() : way === "text" ? text.trim() : photos.length;
  return (
    <Sheet title={t("add_recipe")} onClose={onClose}>
      <Group<Way>
        label={t("add_recipe")}
        value={way}
        onChange={(w) => {
          setWay(w);
          setError(null);
        }}
        options={[
          { value: "link", label: t("from_link"), icon: "link" },
          { value: "photo", label: t("from_photo"), icon: "photo_camera" },
          { value: "text", label: t("from_text"), icon: "notes" },
        ]}
      />
      <form
        style={{ display: "grid", gap: 18 }}
        onSubmit={(e) => {
          e.preventDefault();
          start();
        }}
      >
        {way === "link" && (
          <label className="f">
            {t("link_label")}
            <input id="link" className="field" inputMode="url" autoComplete="off" placeholder="https://" value={link} onChange={(e) => setLink(e.target.value)} />
            <small>{t("link_help")}</small>
          </label>
        )}
        {way === "photo" && (
          <div className="f">
            <label className="btn" style={{ minHeight: 120, flexDirection: "column", borderRadius: 28 }}>
              <Icon name="photo_camera" />
              <span style={{ overflowWrap: "anywhere" }}>
                {photos.length ? photos.map((p) => p.name).join(", ") : t("choose_photos")}
              </span>
              <input id="photos" type="file" accept="image/*" multiple className="sr" onChange={(e) => setPhotos([...(e.target.files ?? [])].slice(0, 6))} />
            </label>
            <small>{t("photo_help")}</small>
          </div>
        )}
        {way === "text" && (
          <label className="f">
            {t("text_label")}
            <textarea id="text" className="field" rows={8} maxLength={20000} value={text} onChange={(e) => setText(e.target.value)} />
          </label>
        )}
        <Problem error={error} />
        {aiOff && !error && way !== "text" && (
          <div className="notice">
            <div>
              <b>{t("ai_reader")}</b>
              <small style={{ display: "block" }}>{t("ai_off")}</small>
            </div>
          </div>
        )}
        {settings?.reader && settings.tokens.left !== null && (
          <small>
            <TokensLeft tokens={settings.tokens} />
          </small>
        )}
        <button className="btn main wide" disabled={!ready || busy}>
          {t(error ? "try_again" : "fetch")}
        </button>
      </form>
      <button className="btn" onClick={() => navigate("/recipes/new")}>
        <Icon name="edit" />
        {t("by_hand")}
      </button>
    </Sheet>
  );
}
