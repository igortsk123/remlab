// Контракт ручки единой страницы «Проверка мешей» (Z177-q33): `GET /api/lab/mesh-audit/cards`. Только типы — без БД, их видит и браузерный код.
// Одна карточка = всё, что раньше отдавали порознь /lab/mesh-audit (карточка, переделка, 3D-адрес) и /lab/mesh-check (отметка, комментарий, журнал).

import type { SectionCount } from "./sections";
import type { AuditItemView, BatchStateView } from "./types";

/** Фильтр списка: все · непроверенные (без отметки) · брак. Тот же набор, что у /lab/mesh-check. */
export type CardFilter = "all" | "todo" | "bad";

/** Раздел «все товары» — сплошной список по номеру, как у /lab/mesh-audit (`?page=N`); остальные — ключи `sections.ts`. */
export { ALL_SECTION } from "./sections";

/** Последнее решение о переделке ПО ТЕКУЩЕМУ поколению меша (то, что поставила «Переделать»/«Брак»); отменённое из журнала уходит — тут его нет. */
export interface CardDecision {
  id: number;
  verdict: string; // redo | replace_needed
  manualAttemptNo: number; // 1, 2 — переделки; 3 — «нужна замена»
  reviewer: string;
  comment: string | null; // «что не так», ≤ 500
  createdAt: string; // ISO
}

/** Строка журнала нажатий «ок»/«брак»/снятие по текущему поколению; не применённые (старая вкладка) тоже здесь, `applied=false`. */
export interface CardMark {
  id: number;
  mark: string; // ok | bad | clear
  applied: boolean;
  reason: string | null; // stale | state_conflict | queued_kept | release_requested
  reviewer: string;
  wasBad: boolean;
  decisionId: number | null;
  cancelledDecisionId: number | null;
  createdAt: string; // ISO
}

/** Версия комментария по текущему поколению; `applied=false` — версия сохранена в журнале, текст карточки не затёрла. */
export interface CardNote {
  id: number;
  body: string;
  reviewer: string;
  applied: boolean;
  reason: string | null; // stale | older
  createdAt: string; // ISO
}

export interface Card {
  /** Все поля карточки как есть (`AuditItemView`): снимки, отметка, комментарий, переделка, `reviewState`, «просмотрено» — ничего не вырезано. */
  item: AuditItemView;
  /** Адрес модели на сервере или null (в залитой партии её нет → постер и «3D — в другой партии»). */
  modelUrl: string | null;
  decision: CardDecision | null;
  /** Последние `LOG_LIMIT` строк журнала, по возрастанию; сколько всего — в `marksTotal`. */
  marks: CardMark[];
  marksTotal: number;
  notes: CardNote[];
  notesTotal: number;
}

export interface CardsResponse {
  section: string; // ключ раздела или ALL_SECTION
  filter: CardFilter;
  page: number;
  pages: number;
  /** Сколько карточек в выбранном разделе под фильтром. */
  total: number;
  /** Весь реестр: сколько меш-карточек, сколько проверено («ок» или «брак»), сколько «просмотрено». */
  progress: { total: number; checked: number; seen: number };
  counts: SectionCount[]; // разделы с «проверено N из M»
  batch: BatchStateView; // партии 3D на сервере
  cards: Card[];
}

export const LOG_LIMIT = 20;
