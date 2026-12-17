// Контракт «Планировка некорректна» на /try (Z44, К13, слово владельца TG 6687): после двух правок рамкой ни одна версия не годится —
// человек жмёт «Планировка некорректна» → «Да»; случай со всеми переделками пишется в лог и разбирается на служебной странице (К14).
// Имена полей и `NekorrektnaRecord` согласованы с p7 (К14) и p3 (К7в): менять только строкой в hod.txt обоим.

import { z } from "zod";

const requestId = z.string().regex(/^[A-Za-z0-9_-]{8,64}$/);
const klyuch = z.string().regex(/^[A-Za-z0-9_-]{22}$/);

/** Тело `POST /api/trial/[id]/nekorrektna`: ключ правки агента и ключ повтора; лишние поля → 422. */
export const trialNekorrektnaIn = z.object({ k: klyuch, request_id: requestId }).strict();
export type TrialNekorrektnaIn = z.infer<typeof trialNekorrektnaIn>;

/** Ответ ручки при успехе: `repeated` — повтор `request_id` или повторное «Да» по тому же заданию (второй записи нет). */
export const trialNekorrektnaOut = z.object({ ok: z.literal(true), repeated: z.boolean(), nekorrektna: z.literal(true) }).strict();
export type TrialNekorrektnaOut = z.infer<typeof trialNekorrektnaOut>;

/** Отказы ручки (закрытый список): `ne_ischerpano` 409 — правки ещё есть; `idet_pravka` 409 — правка ждёт или идёт; `uzhe_podtverzhdeno` 409 —
 *  «Подтвердить планировку» уже нажато. Остальное — как у `dorabotka`: 403 `forbidden`, 404 `not_found`, 410 `expired`, 422 `bad_request`. */
export const trialNekorrektnaOtkaz = z.enum(["ne_ischerpano", "idet_pravka", "uzhe_podtverzhdeno"]);
export type TrialNekorrektnaOtkaz = z.infer<typeof trialNekorrektnaOtkaz>;

export const nekorrektnaStatus = z.enum(["novaya", "razobrana"]);
export type NekorrektnaStatus = z.infer<typeof nekorrektnaStatus>;

/** Версия плана случая: 0 — исходная (то, что человек видел перед первой правкой), 1 и 2 — результаты правок. `plan_path` — файл рядом
 *  с заданием (`nekorrektna/versiya-N.json`), null — байтов версии на томе уже не было. */
export type NekorrektnaVersiya = {
  nomer: 0 | 1 | 2;
  podpis: "iskhodnaya" | "pervaya" | "vtoraya";
  version: number;
  plan_path: string | null;
  /** `zhurnal` — байтов версии на томе уже не было, лежит вектор плана из журнала правки К3; поля нет — обычные байты версии. */
  istochnik?: "zhurnal";
};

/** Правка случая: `zhurnal_dir` — папка копии журнала К3 (`nekorrektna/dorabotka-N`), null — журнала на томе не было (`zhurnal: net`). */
export type NekorrektnaDorabotka = {
  nomer: number;
  oblasti: unknown;
  sostoyanie: string;
  result_version: number | null;
  zhurnal_dir: string | null;
};

/** Состав случая (`trial_nekorrektnye.snimok` и `nekorrektna/snimok.json`). `zhurnal: "net"` — ни одного журнала правок на томе не нашлось.
 *  `foto.path` — путь листа-фото на томе (не копия), null — листа нет. */
export type NekorrektnaSnimok = {
  versii: NekorrektnaVersiya[];
  dorabotki: NekorrektnaDorabotka[];
  foto: { path: string | null };
  vybrano_nomer: 0 | 1 | 2 | null;
  zhurnal?: "net";
  request_id?: string;
};

/** Строка таблицы `trial_nekorrektnye`; время — ISO UTC. */
export type NekorrektnaRecord = {
  id: string;
  job_id: string;
  created_at: string;
  status: NekorrektnaStatus;
  note: string | null;
  razobrana_at: string | null;
  vybrano_nomer: 0 | 1 | 2 | null;
  snimok: NekorrektnaSnimok;
};
