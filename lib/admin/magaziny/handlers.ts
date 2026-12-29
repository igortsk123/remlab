// Ручки «Каталог → Магазины» (Z177-n59a): тела GET-запросов. Тонкие `app/api/admin/magaziny/**/route.ts` только зовут их.
// Только владелец, вошедший в «Админ»: не вошёл — «нет такой» (404), как у остальных /api/admin. Данные — из снимка (`snimok.ts`), базу не трогаем.
// Снимка нет — это не ошибка: 200, пустые списки, `svezhest.ustarel = true` (экран скажет «данных ещё нет»).

import { TOVARY_PER_PAGE, tovaryZapros, type FidyOtvet, type TovarKartaOtvet, type TovaryOtvet } from "@/contracts/magaziny";
import { isAdminRequest } from "@/lib/admin/session";
import { NO_STORE, notFound, serverError } from "@/lib/admin/http";
import { readSnimki, snapshotDir, idTovara, type Snimki } from "@/lib/admin/magaziny/snimok";
import { CSV_MAX, buildFidy, buildMagaziny, fidIdOf, filtrTovarov, mapKarta, mapTovar, svezhestOf, toCsv } from "@/lib/admin/magaziny/view";

export type Deps = {
  /** Проверка входа владельца; по умолчанию настоящая (cookie + список отозванных входов в базе). Тесты без базы подставляют свою. */
  isAdmin?: (req: Request) => Promise<boolean>;
  /** Папка снимков; по умолчанию `CATALOG_SNAPSHOT_DIR`. */
  dir?: string;
  now?: number;
};

const json = (body: unknown, status = 200): Response => Response.json(body, { status, headers: NO_STORE });
const notFoundJson = (): Response => json({ error: "not_found" }, 404);

const MID_RE = /^\d{1,12}$/;

async function gate(req: Request, d: Deps): Promise<Response | null> {
  return (await (d.isAdmin ?? isAdminRequest)(req)) ? null : notFound();
}

type Ctx = { snimki: Snimki; now: number };
const ctxOf = async (d: Deps): Promise<Ctx> => ({ snimki: await readSnimki(d.dir ?? snapshotDir()), now: d.now ?? Date.now() });

/** Магазин из снимка фидов; нет — undefined. */
function magazinOf(s: Snimki, midStr: string) {
  if (!MID_RE.test(midStr)) return undefined;
  const mid = Number(midStr);
  const fs = (s.fidy?.fidy ?? []).filter((f) => f.mid === mid);
  return fs.length ? { mid, fs, domain: fs[0]!.magazin } : undefined;
}

export async function handleMagaziny(req: Request, d: Deps = {}): Promise<Response> {
  const denied = await gate(req, d);
  if (denied) return denied;
  try {
    const c = await ctxOf(d);
    return json(buildMagaziny(c.snimki, c.now));
  } catch {
    return serverError();
  }
}

export async function handleFidy(req: Request, midStr: string, d: Deps = {}): Promise<Response> {
  const denied = await gate(req, d);
  if (denied) return denied;
  try {
    const c = await ctxOf(d);
    const m = magazinOf(c.snimki, midStr);
    if (!m) return notFoundJson();
    const body: FidyOtvet = { svezhest: svezhestOf(c.snimki, c.now), fidy: buildFidy(m.fs, m.mid) };
    return json(body);
  } catch {
    return serverError();
  }
}

function parseQuery(req: Request) {
  const sp = new URL(req.url).searchParams;
  const raw: Record<string, string> = {};
  for (const k of ["q", "fid", "nalichie", "sostoyanie", "page"]) {
    const v = sp.get(k);
    if (v !== null && v !== "") raw[k] = v;
  }
  return tovaryZapros.safeParse(raw);
}

export async function handleTovary(req: Request, midStr: string, d: Deps = {}, csv = false): Promise<Response> {
  const denied = await gate(req, d);
  if (denied) return denied;
  try {
    const z = parseQuery(req);
    if (!z.success) return json({ error: "bad_query" }, 400);
    const c = await ctxOf(d);
    const m = magazinOf(c.snimki, midStr);
    if (!m) return notFoundJson();
    const rows = c.snimki.tovary?.tovary ?? [];
    const fidOf = (mid: number) => fidIdOf(mid, 0);
    const found = filtrTovarov(rows, m.mid, z.data, fidOf);
    const fidId = fidOf(m.mid);
    if (csv) {
      const text = toCsv(found.slice(0, CSV_MAX).map((t) => mapTovar(t, fidId)));
      const day = new Date(c.now).toISOString().slice(0, 10);
      return new Response(text, {
        headers: { ...NO_STORE, "Content-Type": "text/csv; charset=utf-8", "Content-Disposition": `attachment; filename="tovary-${m.domain.replace(/[^A-Za-z0-9.-]/g, "_")}-${day}.csv"` },
      });
    }
    const stranic = Math.max(1, Math.ceil(found.length / TOVARY_PER_PAGE));
    const from = (z.data.page - 1) * TOVARY_PER_PAGE;
    const body: TovaryOtvet = {
      svezhest: svezhestOf(c.snimki, c.now),
      magazin: { id: m.mid, domain: m.domain },
      naideno: found.length,
      vsego: rows.reduce((a, t) => a + (t.shop_mid === m.mid ? 1 : 0), 0),
      page: z.data.page,
      per_page: TOVARY_PER_PAGE,
      stranic,
      items: found.slice(from, from + TOVARY_PER_PAGE).map((t) => mapTovar(t, fidId)),
    };
    return json(body);
  } catch {
    return serverError();
  }
}

export async function handleKarta(req: Request, midStr: string, id: string, d: Deps = {}): Promise<Response> {
  const denied = await gate(req, d);
  if (denied) return denied;
  try {
    const c = await ctxOf(d);
    const m = magazinOf(c.snimki, midStr);
    if (!m) return notFoundJson();
    const t = c.snimki.tovary?.poId.get(id);
    if (!t || t.shop_mid !== m.mid || idTovara(t) !== id) return notFoundJson();
    const body: TovarKartaOtvet = { svezhest: svezhestOf(c.snimki, c.now), tovar: mapKarta(t, fidIdOf(m.mid, 0), m.domain) };
    return json(body);
  } catch {
    return serverError();
  }
}
