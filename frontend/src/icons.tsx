const files = import.meta.glob<string>(
  "/node_modules/@material-symbols/svg-600/rounded/{skillet,oven_gen,microwave_gen,multicooker,nutrition,air,oil_barrel,blender,calendar_month,shopping_basket,kitchen,menu_book,keep,keep-fill,add,remove,photo_camera,link,edit,receipt_long,check,close,delete,ac_unit,timer,group,settings,search,arrow_back,chevron_left,chevron_right,warning,open_in_new,notes,content_copy,restaurant,cooking,bakery_dining}.svg",
  { query: "?raw", import: "default", eager: true, exhaustive: true },
);
const inner: Record<string, string> = {};
for (const [path, svg] of Object.entries(files)) {
  const name = path.split("/").pop()!.replace(".svg", "");
  inner[name] = svg.replace(/^[^>]*>/, "").replace("</svg>", "");
}

/* Material Symbols has no air fryer or fryer basket, so these two are drawn here. */
inner.airfryer =
  '<path d="M250-860h460q54 0 91 40t33 94l-46 520q-5 54-44 90t-93 36H309q-54 0-93-36t-44-90l-46-520q-4-54 33-94t91-40Zm0 92q-14 0-24 11t-9 25l14 162h498l14-162q1-14-9-25t-24-11H250Zm-11 290 24 264q2 18 15 30t31 12h342q18 0 31-12t15-30l24-264H560v92q0 25-17 42t-42 17h-42q-25 0-42-17t-17-42v-92H239Zm241-152q-20 0-34-14t-14-34q0-20 14-34t34-14q20 0 34 14t14 34q0 20-14 34t-34 14Z"/>';
inner.fryer =
  '<path d="M150-520h530l214-150q17-12 36-8t30 20q11 17 7 36t-20 30L720-428l-38 236q-8 50-46 82t-88 32H282q-50 0-88-32t-46-82l-48-272q-5-23 10-39.500T150-520Zm52 92 38 220q3 17 15 27.500t27 10.500h266q15 0 27-10.500t15-27.500l36-220H202Zm88-180-60-190q-6-18 3-34t27-22q18-6 34 3t22 27l68 216H290Zm150 0v-226q0-19 13.500-32.500T486-880q19 0 32.500 13.500T532-834v226h-92Zm146 0 52-176q6-18 22-27t34-3q18 6 27 22t3 34l-46 150h-92Z"/>';

export type IconName =
  | "skillet" | "oven_gen" | "microwave_gen" | "multicooker" | "nutrition" | "blender"
  | "airfryer" | "fryer" | "calendar_month" | "shopping_basket" | "kitchen" | "menu_book" | "keep"
  | "keep-fill" | "add" | "remove" | "photo_camera" | "link" | "edit" | "receipt_long" | "check"
  | "close" | "delete" | "ac_unit" | "timer" | "group" | "settings" | "search" | "arrow_back"
  | "chevron_left" | "chevron_right" | "warning" | "open_in_new" | "notes" | "content_copy"
  | "restaurant" | "cooking";

export function Icon({ name, className }: { name: IconName; className?: string }) {
  return (
    <svg
      viewBox="0 -960 960 960"
      className={className}
      aria-hidden="true"
      dangerouslySetInnerHTML={{ __html: inner[name] ?? "" }}
    />
  );
}

/** The scalloped shapes of Material Expressive: a circle with waves on it. */
export function Blob({ waves = 8, depth = 0.09 }: { waves?: number; depth?: number }) {
  const points = Array.from({ length: 181 }, (_, i) => {
    const angle = (i / 180) * Math.PI * 2;
    const radius = 46 * (1 - depth + depth * Math.cos(angle * waves));
    return `${(50 + radius * Math.cos(angle)).toFixed(1)} ${(50 + radius * Math.sin(angle)).toFixed(1)}`;
  });
  return (
    <svg viewBox="0 0 100 100" className="blob" aria-hidden="true">
      <path d={`M${points.join("L")}Z`} />
    </svg>
  );
}
