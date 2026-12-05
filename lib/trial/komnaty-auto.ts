// Таблица комнат (С1) человеку не показывается: система сама делает «Далее» с прочитанными значениями — как если бы человек нажал его без правок
// (владелец 30.11, TG 2333: «таблицу с размерами не показывай её человеку, сам нажимай „Далее“, чтобы человек этот экран не видел»).
// Решение — ОДНО место, чистая функция; применяет её `repo-komnaty.ts:acceptWorkerKomnaty` при приёме таблицы от воркера.
// Выключатель — `config.ts:trialKomnatyShow` (`TRIAL_KOMNATY_SHOW=1` возвращает таблицу).

import type { TrialKomnatyDoc } from "@/contracts/trial";

/** На листе несколько квартир и ни одна не совпала с общей: выбрать должен человек (`doc.vyborNuzhen`, директор 29.11) — система выбрала бы наугад. */
export const chooseByHuman = (doc: Pick<TrialKomnatyDoc, "vyborNuzhen" | "kvartiry"> | null): boolean =>
  !!doc?.vyborNuzhen && (doc.kvartiry?.length ?? 0) >= 2;

/** Нужна рамка покупателя (`doc.ramkaNuzhna`, план try-ramka-kvartiry-01): на листе несколько квартир или лишнее; выставляет воркер при включённом `try-ramka.json`. */
export const ramkaNuzhna = (doc: Pick<TrialKomnatyDoc, "ramkaNuzhna"> | null): boolean => !!doc?.ramkaNuzhna;

/** Нажать «Далее» за человека? Да — когда таблицу не показываем (`show` ложь), выбирать квартиру не нужно и рамку просить не нужно; иначе задание ждёт человека
 *  (`wait`), как раньше. */
export const komnatyAutoGo = (doc: Pick<TrialKomnatyDoc, "vyborNuzhen" | "kvartiry" | "ramkaNuzhna"> | null, show: boolean): boolean =>
  !show && !chooseByHuman(doc) && !ramkaNuzhna(doc);

/** Журнал «Далее» от системы: без правок; `request_id` — метка, по которой повторное «Далее» человека не примется за своё (`goKomnaty`: not_waiting). */
export const AUTO_GO_REQUEST = "auto-komnaty-go";
