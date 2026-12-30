// Адаптер отметок владельца в Каталоге → приёмка мешей (Z177-n59з/и/n99; ответ a5 `T-20261229-z258/c2-otmetki-vladelca.md`, проект a5w2 `T-20261229-z259/otmetki-proekt.md`).
// ВТОРОЙ ТАБЛИЦЫ НЕТ — всё идёт через `pressMark` (та же транзакция, что кнопки «ок»/«брак» на /lab/mesh-check: журнал нажатий, отметка карточки, решение переделки):
//   «Проверен» = ok при пустой отметке · «Брак» = bad (решение redo/replace_needed → очередь переделки; ok → bad одним нажатием) · «Не брак» = ok при bad (отмена решения;
//   в очереди — отмена конвейером, пока статус «брак» не подтверждён ACK `cancelled`).
// Вердикт `accepted` в `decide`/`owner_verdict` НЕ кладём: DEV любой вердикт кроме redo трактует как «нужна замена» и отвязывает модель (проект a5w2 §0 п.2).
// Ключ товара: `sku = <mid>:<eid>` (`mesh_audit_items.sku`), id модели в Каталоге — `<mid>_<eid>`. Итог — `marks.ownerStatus` (единственный источник).
// Защита «модель обновилась» (a8 п.1): экран присылает `gk` — ключ модели, которую он показал; с базой он сверяется в момент клика, расхождение — 409 `stale`, записи нет.

import { desc, eq, inArray, like } from "drizzle-orm";
import { db } from "@/lib/db";
import { meshAuditDecisions, meshAuditItems } from "@/db/schema";
import { ownerStatus, type Press } from "@/lib/mesh-audit/marks";
import { pressMark } from "@/lib/mesh-audit/repo-marks";
import type { Itog } from "@/contracts/magaziny";
import { prichinaBraka, type OtmetkaIskhod, type ProverkaStore, type ProverkaZapis } from "./proverka";

export const skuOf = (mid: number, eid: string): string => `${mid}:${eid}`;
const REVIEWER_MAX = 40;   // mesh_audit_marks_reviewer_len
type Item = typeof meshAuditItems.$inferSelect;

async function kartochka(mid: number, eid: string): Promise<Item | undefined> {
  const [row] = await db().select().from(meshAuditItems).where(eq(meshAuditItems.sku, skuOf(mid, eid))).limit(1);
  return row;
}

const bezKarty: OtmetkaIskhod = { ok: false, http: 404, code: "not_found", error: "товара нет в приёмке мешей" };
const staleOtvet: OtmetkaIskhod = { ok: false, http: 409, code: "stale", error: "модель обновилась, обновите страницу" };
const itogOf = (i: Item): Itog => ownerStatus(i);
const kogdaOf = (i: Item): string => (i.markAt ?? i.updatedAt).toISOString();
const povtor = (i: Item): OtmetkaIskhod => ({ ok: true, kogda: kogdaOf(i), itog: itogOf(i), gk: i.generationKey, povtor: true });

/** Одно нажатие приёмки. Ключ модели — тот, что видел экран (`gk`); ключ повтора — состояние карточки на момент клика: сетевой повтор того же клика не даёт второй записи. */
async function nazhat(item: Item, press: Press, kto: string, gk: string, comment?: string): Promise<OtmetkaIskhod> {
  const expected = item.mark === "ok" || item.mark === "bad" ? item.mark : null;
  const r = await pressMark({
    itemId: item.id,
    generationKey: gk,
    press,
    expected,
    reviewer: kto.slice(0, REVIEWER_MAX) || "owner",
    ...(comment ? { comment } : {}),
    idemKey: `katalog:${item.sku}:${gk}:${press}:${expected ?? "-"}:${item.markAt?.getTime() ?? 0}`,
  });
  if (r.http !== 200) return { ok: false, http: r.http, code: r.body.code, error: r.body.error };
  const posle = await kartochka(Number(item.sku.split(":")[0]), item.sku.slice(item.sku.indexOf(":") + 1));
  if (!posle) return bezKarty;
  return { ok: true, kogda: kogdaOf(posle), itog: itogOf(posle), gk: posle.generationKey, ...("duplicate" in r.body && r.body.duplicate ? { povtor: true as const } : {}) };
}

export const meshStore: ProverkaStore = {
  async chitat(mid: number): Promise<Map<string, ProverkaZapis> | null> {
    const rows = await db().select().from(meshAuditItems).where(like(meshAuditItems.sku, `${mid}:%`));
    const out = new Map<string, ProverkaZapis>();
    // причина брака («Что не так») лежит в журнале решений, не в карточке: одним запросом на весь магазин и только для тех, у кого сейчас брак/замена
    const brakIds = rows.filter((i) => ["brak", "zamena"].includes(itogOf(i))).map((i) => i.id);
    const zhurnal = brakIds.length
      ? await db().select({ itemId: meshAuditDecisions.itemId, generationKey: meshAuditDecisions.generationKey, comment: meshAuditDecisions.comment }).from(meshAuditDecisions).where(inArray(meshAuditDecisions.itemId, brakIds)).orderBy(desc(meshAuditDecisions.id))
      : [];
    for (const i of rows) {
      const itog = itogOf(i);
      const status = itog === "ozhidaet" ? "ozhidaet" : itog === "brak" || itog === "zamena" ? "brak" : "proveren";
      const comment = prichinaBraka(itog, i.generationKey, zhurnal.filter((z) => z.itemId === i.id));
      out.set(`${mid}_${i.sku.slice(`${mid}:`.length)}`, { status, kto: i.markBy ?? "owner", kogda: kogdaOf(i), itog, gk: i.generationKey, comment });
    }
    return out;
  },

  async proveren(mid, eid, kto, gk) {
    const item = await kartochka(mid, eid);
    if (!item) return bezKarty;
    if (item.generationKey !== gk) return staleOtvet;
    const s = itogOf(item);
    if (s === "proveren" || s === "ne_brak") return povtor(item);
    if (s === "brak" || s === "zamena") return { ok: false, http: 409, code: "brak_stoit", error: "сначала снимите брак («Не брак»)" };
    return nazhat(item, "ok", kto, gk);
  },

  async brak(mid, eid, kto, gk, comment) {
    const item = await kartochka(mid, eid);
    if (!item) return bezKarty;
    if (item.generationKey !== gk) return staleOtvet;
    const s = itogOf(item);
    // «замена» и «брак» с отметкой bad — повтор; «брак» при отметке ok (снятие ждёт конвейера) — владелец передумал: ставим bad снова
    if (s === "zamena" || (s === "brak" && item.mark === "bad")) return povtor(item);
    return nazhat(item, "bad", kto, gk, comment);   // «ок» поверх не снимаем отдельным нажатием: планировщик допускает ok → bad одним шагом
  },

  async neBrak(mid, eid, kto, gk) {
    const item = await kartochka(mid, eid);
    if (!item) return bezKarty;
    if (item.generationKey !== gk) return staleOtvet;
    if (item.mark !== "bad") {
      const s = itogOf(item);
      if (s === "brak" || s === "zamena") {
        // «Не брак» уже нажали, а конвейер ещё не подтвердил (или ответил too_late: переделка пошла): текст о приёмке мешей тут был бы неверным
        if (item.mark === "ok") return { ok: false, http: 409, code: "pending", error: "снятие брака отправлено — ждём подтверждения конвейера; если переделка уже началась, она дойдёт до конца" };
        // брак поставлен решением на /lab/mesh-audit без отметки — снимать нечем отсюда
        return { ok: false, http: 409, code: "state_conflict", error: "брак поставлен в приёмке мешей — снимите его там" };
      }
      return povtor(item);   // брака нет — ничего не меняем, 200 (двойной клик не ошибка)
    }
    return nazhat(item, "ok", kto, gk);
  },
};
