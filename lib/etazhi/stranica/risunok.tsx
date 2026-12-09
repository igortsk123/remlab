// «Доработать»: план новой версии рисует сама страница — ТЕМ ЖЕ компонентом, что /try и сборщик страницы этажей (`PlanSvg`,
// панели — `ownerPanels` + `planFacts`, копия для 3D — `planForWalk`). Своего рисования здесь нет: вход — plan и result версии.

import { renderToStaticMarkup } from "react-dom/server";

import { PlanSvg } from "@/components/trial/PlanEdit2D";
import type { Itog } from "@/lib/etazhi/stranica/api";
import { planTitle } from "@/lib/trial/owner-check";
import { planForWalk } from "@/lib/trial/plan-current";
import { centerOf, doorArc, geo, initOps, viewBox } from "@/lib/trial/plan-edit";
import { ownerPanels, planFacts } from "@/lib/trial/repo-owner-plan";

/** Токены цвета рисунка (как на живой /try) — картинка живёт отдельным файлом и переменных страницы не видит. */
const TOKENS = ":root{--color-bg-primary:#fbf8f3;--color-bg-secondary_alt:#fafaf9;--color-fg-primary:#1c1917;--color-fg-secondary:#44403c;" +
  "--color-utility-blue-500:oklch(62.3% .214 259.815);--color-text-primary:#292524;--color-text-tertiary:#57534e;--color-brand-500:#b06a4a;--color-brand-600:#9a5a3d}" +
  "text{font-family:Inter,-apple-system,'Segoe UI',Roboto,Arial,sans-serif}";

export type Uroven = { id: string; name: string; svg: string; url: string };

type PlanLevels = { levels?: { id?: unknown; name?: unknown }[] };
export const urovniPlana = (plan: unknown): { id: string; name: string }[] =>
  ((plan as PlanLevels)?.levels ?? []).map((l, i) => ({ id: String(l.id ?? `L${i}`), name: typeof l.name === "string" && l.name ? l.name : `План ${i + 1}` }));

/** `css` — правила классов рисунка из `plan-edit.module.css` (кладёт сборщик). */
export function narisovat(itog: Pick<Itog, "plan" | "result">, css: string): Uroven[] {
  type P = { rooms?: { id: string }[] };
  const panels = ((itog.result.panels ?? []) as P[]).map((p) => ({ ...p, rooms: (p.rooms ?? []).map((r) => ({ ...r, src_id: r.id })) }));
  const urovni = urovniPlana(itog.plan);
  return ownerPanels({ trial: { panels } }, planFacts(JSON.stringify(itog.plan))).filter((p) => p.walls.length && p.rooms.length).map((panel) => {
    const gs = panel.walls.map(geo);
    const ops = initOps(panel);
    const base = viewBox(panel, 45), cen = centerOf(base);
    const leafs = ops.filter((o) => o.kind === "door").flatMap((o) => { const d = doorArc(gs[o.wall]!, o, cen); return [d.leaf, d.hinge, d.close]; });
    const x0 = Math.min(base.x, ...leafs.map((q) => q[0] - 15)), y0 = Math.min(base.y, ...leafs.map((q) => q[1] - 15));
    const x1 = Math.max(base.x + base.w, ...leafs.map((q) => q[0] + 15)), y1 = Math.max(base.y + base.h, ...leafs.map((q) => q[1] + 15));
    const vb = { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
    const body = renderToStaticMarkup(<PlanSvg panel={panel} gs={gs} vb={vb} ops={ops} sel={null} mode={null} k={base.w / 460} fontPx={13} />);
    const svg = body.replace(/^<svg /, `<svg width="${Math.round(vb.w)}" height="${Math.round(vb.h)}" `).replace(/>/, `><style>${TOKENS}${css}</style>`);
    const u = urovni[Number(panel.id.slice(1))] ?? { id: panel.id, name: panel.id };
    return { ...u, svg, url: svgUrl(svg) };
  });
}

export const svgUrl = (svg: string): string => `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;

/** Поля чтения, которых просмотрщик 3D не знает: оставить — он покажет поверх плана английскую плашку (сборщик страницы их тоже убирает). */
const LISHNIE = { plan: ["image_px", "sheet_view"], walls: ["px_from", "px_to"], rooms: ["length", "width"], furniture: ["room"] } as const;

/** Адрес 3D новой версии: просмотрщик берёт план из `#plan=` (base64url), файл на сервере не нужен. */
export function adres3d(pw: string, plan: Itog["plan"]): string {
  const p = JSON.parse(planForWalk(JSON.stringify(plan), null, "ru", planTitle("ru"))) as Record<string, unknown> & { levels?: Record<string, unknown>[] };
  for (const k of LISHNIE.plan) delete p[k];
  for (const lv of p.levels ?? []) {
    for (const vid of ["walls", "rooms", "furniture"] as const) {
      for (const el of (lv[vid] ?? []) as Record<string, unknown>[]) for (const k of LISHNIE[vid]) delete el[k];
    }
  }
  let bin = "";
  for (const b of new TextEncoder().encode(JSON.stringify(p))) bin += String.fromCharCode(b);
  const u = new URL(pw);
  u.searchParams.set("lang", "ru");
  u.searchParams.set("issues", "0");
  u.hash = `plan=${btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "")}`;
  return u.href;
}
