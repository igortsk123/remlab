// Серверный слой единой страницы «Проверка мешей» (Z177-q33): ОДИН запрос отдаёт карточки страницы вместе с решением о переделке, журналом нажатий
// «ок/брак», версиями комментария, адресом модели и счётчиками. Данные и правила прежние (`repo-items`, `repo-check`, `repo-marks`, `repo-notes`);
// здесь только сборка — поэтому у ручки нет записи, а каждое поле карточки берётся из тех же таблиц, что и на двух старых страницах.

import { and, asc, count, desc, inArray, isNotNull } from "drizzle-orm";
import { db } from "@/lib/db";
import { meshAuditDecisions, meshAuditItems, meshAuditMarks, meshAuditNotes } from "@/db/schema";
import { ALL_SECTION, LOG_LIMIT, type Card, type CardDecision, type CardFilter, type CardMark, type CardNote, type CardsResponse } from "./cards-types";
import { batchState, servedSkus } from "./repo-batches";
import { listSection, sectionCounts } from "./repo-check";
import { toView, type AuditItem } from "./repo-items";
import { batchOfPage, clampPage, pageCount } from "./rules";
import { firstOpenSection, sectionByKey } from "./sections";

const FILTERS: readonly CardFilter[] = ["all", "todo", "bad"];

export interface CardsQuery {
  s?: string;
  f?: string;
  p?: string;
}

/** Раздел из запроса: «все товары», известный раздел с карточками или — как у /lab/mesh-check — первый, где остались непроверенные. */
export function pickSection(s: string | undefined, counts: readonly { key: string }[], open: string | undefined): string {
  if (s === ALL_SECTION) return ALL_SECTION;
  if (s && sectionByKey(s) && counts.some((c) => c.key === s)) return s;
  return open ?? "divan";
}

export function pickFilter(f: string | undefined): CardFilter {
  return FILTERS.find((x) => x === f) ?? "all";
}

const iso = (d: Date): string => d.toISOString();

/** Старая залитая партия (без списка sku) — по номеру партии страницы. Номер страницы совпадает с номером партии только у сплошного списка без фильтра
 *  (как на /lab/mesh-audit); у «непроверенных» и «брака» он другой — тогда модель берётся только по sku, иначе карточке досталась бы модель чужой партии. */
export function legacyToken(section: string, filter: CardFilter, page: number, legacy: ReadonlyMap<number, string>): string | undefined {
  return section === ALL_SECTION && filter === "all" ? legacy.get(batchOfPage(page)) : undefined;
}

async function journals(items: readonly AuditItem[]): Promise<{ decisions: Map<number, CardDecision>; marks: Map<number, CardMark[]>; notes: Map<number, CardNote[]> }> {
  const decisions = new Map<number, CardDecision>();
  const marks = new Map<number, CardMark[]>();
  const notes = new Map<number, CardNote[]>();
  if (items.length === 0) return { decisions, marks, notes };
  const ids = items.map((i) => i.id);
  const gen = new Map(items.map((i) => [i.id, i.generationKey] as const));
  const d = db();
  // решение — самое новое по текущему поколению (старые поколения — про прежний меш)
  for (const r of await d.select().from(meshAuditDecisions).where(inArray(meshAuditDecisions.itemId, ids)).orderBy(desc(meshAuditDecisions.id))) {
    if (r.generationKey !== gen.get(r.itemId) || decisions.has(r.itemId)) continue;
    decisions.set(r.itemId, { id: r.id, verdict: r.verdict, manualAttemptNo: r.manualAttemptNo, reviewer: r.reviewer, comment: r.comment, createdAt: iso(r.createdAt) });
  }
  for (const r of await d.select().from(meshAuditMarks).where(inArray(meshAuditMarks.itemId, ids)).orderBy(asc(meshAuditMarks.id))) {
    if (r.generationKey !== gen.get(r.itemId)) continue;
    const list = marks.get(r.itemId) ?? [];
    list.push({
      id: r.id, mark: r.mark, applied: r.applied, reason: r.reason, reviewer: r.reviewer, wasBad: r.wasBad,
      decisionId: r.decisionId, cancelledDecisionId: r.cancelledDecisionId, createdAt: iso(r.createdAt),
    });
    marks.set(r.itemId, list);
  }
  for (const r of await d.select().from(meshAuditNotes).where(inArray(meshAuditNotes.itemId, ids)).orderBy(asc(meshAuditNotes.id))) {
    if (r.generationKey !== gen.get(r.itemId)) continue;
    const list = notes.get(r.itemId) ?? [];
    list.push({ id: r.id, body: r.body, reviewer: r.reviewer, applied: r.applied, reason: r.reason, createdAt: iso(r.createdAt) });
    notes.set(r.itemId, list);
  }
  return { decisions, marks, notes };
}

export async function loadCards(q: CardsQuery): Promise<CardsResponse> {
  const counts = await sectionCounts();
  const section = pickSection(q.s, counts, firstOpenSection(counts));
  const filter = pickFilter(q.f);
  const head = await listSection(section, filter, 1);
  const pages = pageCount(head.total);
  const page = clampPage(q.p, pages);
  const { items, total } = page === 1 ? head : await listSection(section, filter, page);

  const batch = await batchState();
  const served = await servedSkus(batch);
  // сплошной список без фильтра нумеруется как у /lab/mesh-audit — для старых залитых партий без списка sku берём партию страницы (см. legacyToken)
  const legacy = legacyToken(section, filter, page, served.legacy);
  const modelUrl = (sku: string, modelPath: string): string | null => {
    const token = served.bySku.get(sku) ?? legacy;
    return token ? `/test/mesh-audit/releases/${token}/${modelPath}` : null;
  };

  const j = await journals(items);
  const seen = (await db().select({ n: count() }).from(meshAuditItems).where(and(isNotNull(meshAuditItems.seenAt))))[0]?.n ?? 0;
  const cards: Card[] = items.map((it) => {
    const marks = j.marks.get(it.id) ?? [];
    const notes = j.notes.get(it.id) ?? [];
    return {
      item: toView(it),
      modelUrl: modelUrl(it.sku, it.modelPath),
      decision: j.decisions.get(it.id) ?? null,
      marks: marks.slice(-LOG_LIMIT),
      marksTotal: marks.length,
      notes: notes.slice(-LOG_LIMIT),
      notesTotal: notes.length,
    };
  });
  return {
    section,
    filter,
    page,
    pages,
    total,
    progress: { total: counts.reduce((a, c) => a + c.total, 0), checked: counts.reduce((a, c) => a + c.checked, 0), seen },
    counts,
    batch,
    cards,
  };
}
