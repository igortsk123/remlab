// Ручки «Каталог → Магазины» (Z177-n59a): тела GET-запросов. Тонкие `app/api/admin/magaziny/**/route.ts` только зовут их.
// Только владелец, вошедший в «Админ»: не вошёл — «нет такой» (404), как у остальных /api/admin. Данные — из снимка c3 (`snimok.ts`), базу не трогаем.
// Снимка нет — это не ошибка: 200, пустые списки, `svezhest.ustarel = true` (экран скажет «Снимка ещё нет»).

import { TOVARY_PER_PAGE, otmetkaZapros, tovaryZapros, type FidyOtvet, type OtmetkaOtvet, type TovarKartaOtvet, type TovaryOtvet } from "@/contracts/magaziny";
import { adminActorOfRequest, isAdminRequest } from "@/lib/admin/session";
import { foreignOrigin } from "@/lib/http/origin";
import { otmetkaDopusk, type OtmetkaDopuskDeps } from "@/lib/admin/magaziny/otmetka";
import { HranilisheNePodklyucheno, hranilisheNePodklyucheno, type ProverkaStore, type ProverkaZapis } from "@/lib/admin/magaziny/proverka";
import { NO_STORE, notFound, serverError } from "@/lib/admin/http";
import { readMagaziny, readTovary, snapshotDir } from "@/lib/admin/magaziny/snimok";
import { CSV_MAX, buildFid, buildMagaziny, filtrTovarov, mapKarta, mapTovar, svezhestOf, toCsv } from "@/lib/admin/magaziny/view";

export type Deps = {
  /** Проверка входа владельца; по умолчанию настоящая (cookie + список отозванных входов в базе). Тесты без базы подставляют свою. */
  isAdmin?: (req: Request) => Promise<boolean>;
  /** Папка снимков; по умолчанию `CATALOG_SNAPSHOT_DIR`. */
  dir?: string;
  now?: number;
  /** Хранилище отметок приёмки (a5); по умолчанию «не подключено»: статусы — null, запись — 503. */
  store?: ProverkaStore;
  /** Допуск POST otmetka (a11): вход, роль владельца, частота; тесты подставляют свои. По умолчанию — настоящие. */
  dopusk?: OtmetkaDopuskDeps;
  /** «Кто» для записи; по умолчанию маска телефона из cookie входа. */
  kto?: (req: Request) => string;
};

const json = (body: unknown, status = 200): Response => Response.json(body, { status, headers: NO_STORE });
const notFoundJson = (): Response => json({ error: "not_found" }, 404);

const MID_RE = /^\d{1,12}$/;

async function gate(req: Request, d: Deps): Promise<Response | null> {
  return (await (d.isAdmin ?? isAdminRequest)(req)) ? null : notFound();
}

/** Отметки приёмки магазина; хранилище молчит или упало — null (статус неизвестен, список не падает). */
async function zapisiOf(d: Deps, mid: number): Promise<Map<string, ProverkaZapis> | null> {
  try {
    return await (d.store ?? hranilisheNePodklyucheno).chitat(mid);
  } catch {
    return null;
  }
}

const dirOf = (d: Deps): string => d.dir ?? snapshotDir();
const nowOf = (d: Deps): number => d.now ?? Date.now();

export async function handleMagaziny(req: Request, d: Deps = {}): Promise<Response> {
  const denied = await gate(req, d);
  if (denied) return denied;
  try {
    return json(buildMagaziny(await readMagaziny(dirOf(d)), nowOf(d)));
  } catch {
    return serverError();
  }
}

/** Магазин из снимка магазинов по номеру из адреса; нет — undefined. */
async function magazinOf(d: Deps, midStr: string) {
  if (!MID_RE.test(midStr)) return undefined;
  const snimok = await readMagaziny(dirOf(d));
  const m = snimok?.magaziny.find((x) => x.mid === Number(midStr));
  return snimok && m ? { snimok, m } : undefined;
}

export async function handleFidy(req: Request, midStr: string, d: Deps = {}): Promise<Response> {
  const denied = await gate(req, d);
  if (denied) return denied;
  try {
    const f = await magazinOf(d, midStr);
    if (!f) return notFoundJson();
    const body: FidyOtvet = { svezhest: svezhestOf(f.snimok.sdelano, undefined, nowOf(d)), fidov: f.m.fidov, vtoroj_fid_ne_podklyuchen: f.m.fidov < 2, fidy: [buildFid(f.m, f.snimok.fidy[String(f.m.mid)] ?? [], f.snimok)] };
    return json(body);
  } catch {
    return serverError();
  }
}

function parseQuery(req: Request) {
  const sp = new URL(req.url).searchParams;
  const raw: Record<string, string> = {};
  for (const k of ["q", "fid", "nalichie", "sostoyanie", "status", "page"]) {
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
    const f = await magazinOf(d, midStr);
    if (!f) return notFoundJson();
    const snimok = await readTovary(f.m.mid, dirOf(d));
    const rows = snimok?.tovary ?? [];
    const zapisi = await zapisiOf(d, f.m.mid);
    const found = filtrTovarov(rows, f.m.mid, z.data, zapisi);
    if (csv) {
      const text = toCsv(found.slice(0, CSV_MAX).map((t) => mapTovar(t, nowOf(d), zapisi)));
      const day = new Date(nowOf(d)).toISOString().slice(0, 10);
      return new Response(text, {
        headers: { ...NO_STORE, "Content-Type": "text/csv; charset=utf-8", "Content-Disposition": `attachment; filename="tovary-${f.m.magazin.replace(/[^A-Za-z0-9.-]/g, "_")}-${day}.csv"` },
      });
    }
    const stranic = Math.max(1, Math.ceil(found.length / TOVARY_PER_PAGE));
    const from = (z.data.page - 1) * TOVARY_PER_PAGE;
    const body: TovaryOtvet = {
      svezhest: svezhestOf(f.snimok.sdelano, snimok?.sdelano ?? null, nowOf(d)),
      magazin: { id: f.m.mid, domain: f.m.magazin },
      naideno: found.length,
      vsego: rows.length,
      page: z.data.page,
      per_page: TOVARY_PER_PAGE,
      stranic,
      items: found.slice(from, from + TOVARY_PER_PAGE).map((t) => mapTovar(t, nowOf(d), zapisi)),
    };
    return json(body);
  } catch {
    return serverError();
  }
}

/** Номер товара из адреса: кривой `%` (`%E0%A4%A`) не должен ронять ручку 500 раньше проверки владельца — отдаём как есть, дальше будет 404. */
export function safeDecode(s: string): string {
  try {
    return decodeURIComponent(s);
  } catch {
    return s;
  }
}

export async function handleKarta(req: Request, midStr: string, id: string, d: Deps = {}): Promise<Response> {
  const denied = await gate(req, d);
  if (denied) return denied;
  try {
    const f = await magazinOf(d, midStr);
    if (!f) return notFoundJson();
    const snimok = await readTovary(f.m.mid, dirOf(d));
    const t = snimok?.poId.get(id);
    if (!snimok || !t || t.mid !== f.m.mid) return notFoundJson();
    const body: TovarKartaOtvet = { svezhest: svezhestOf(f.snimok.sdelano, snimok.sdelano, nowOf(d)), tovar: mapKarta(t, f.m.magazin, nowOf(d), f.snimok.stili_porog, await zapisiOf(d, f.m.mid)) };
    return json(body);
  } catch {
    return serverError();
  }
}

/**
 * POST …/tovary/<id>/otmetka {action} — отметка владельца. Допуск — `otmetkaDopusk` (a11, n59ж): вход живой + роль владельца + частота; не владелец → 404, избыток → 429.
 * `proveren` / `brak` пишут отметку «кто/когда» в хранилище приёмки, `ne_brak` снимает брак («проверен» не трогает; брака нет — ничего не меняет, 200).
 * Отметка — только у «Модель есть» (иначе 409 `net_modeli`). Хранилище не подключено — 503 `hranilishche_ne_podklyucheno`, отметка не теряется молча.
 */
export async function handleOtmetka(req: Request, midStr: string, id: string, d: Deps = {}): Promise<Response> {
  const denied = await otmetkaDopusk(req, d.dopusk ?? (d.isAdmin ? { isAdmin: d.isAdmin } : {}));
  if (denied) return denied;
  if (foreignOrigin(req)) return json({ error: "forbidden" }, 403);
  try {
    let raw: unknown = null;
    try {
      raw = await req.json();
    } catch {
      raw = null;
    }
    const z = otmetkaZapros.safeParse(raw);
    if (!z.success) return json({ error: "bad_body" }, 400);
    const f = await magazinOf(d, midStr);
    if (!f) return notFoundJson();
    const snimok = await readTovary(f.m.mid, dirOf(d));
    const t = snimok?.poId.get(id);
    if (!snimok || !t || t.mid !== f.m.mid) return notFoundJson();
    if (t.sostoyanie !== "model_est") return json({ error: "net_modeli" }, 409);
    const store = d.store ?? hranilisheNePodklyucheno;
    const kto = (d.kto ?? ((r: Request) => adminActorOfRequest(r)))(req);
    const kogda = new Date(nowOf(d)).toISOString();
    const action = z.data.action;
    let status: OtmetkaOtvet["status_proverki"];
    let zapis: { kto: string; kogda: string } | null = { kto, kogda };
    if (action === "ne_brak") {
      const vse = await store.chitat(f.m.mid);
      if (vse === null) throw new HranilisheNePodklyucheno();
      const tek = vse.get(t.model_id) ?? null;
      if (tek?.status === "brak") {
        await store.snyat(f.m.mid, t.model_id);
        status = "ozhidaet_proverki";
        zapis = null;
      } else {
        status = tek ? "proveren" : "ozhidaet_proverki";
        zapis = tek ? { kto: tek.kto, kogda: tek.kogda } : null;
      }
    } else {
      await store.zapisat(f.m.mid, t.model_id, action, kto, kogda);
      status = action === "proveren" ? "proveren" : "ozhidaet_peredelki";
    }
    const body: OtmetkaOtvet = { ok: true, id: t.model_id, status_proverki: status, kto: zapis?.kto ?? null, kogda: zapis?.kogda ?? null };
    return json(body);
  } catch (e) {
    if (e instanceof HranilisheNePodklyucheno) return json({ error: "hranilishche_ne_podklyucheno" }, 503);
    return serverError();
  }
}
