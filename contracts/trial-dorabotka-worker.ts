// «Поправить рамкой» (Z44, К10): что воркер правки получает при claim строки очереди `kind='oblast'`, что отдаёт при публикации и какими кодами
// сообщает сбой. Текста человека нет (владелец TG 6550). Серверная часть — `lib/trial/repo-dorabotka-worker.ts`; воркер — `tools/floorplan/dorabotka_try_worker.py`.
import { z } from "zod";
import type { TrialOpeningEdit, TrialRoomEdit } from "@/contracts/trial";

/** Коды сбоя правки, которые воркер шлёт в `…/rebuild/fail` (к общим кодам пересборки):
 *  `pozzhe` — окно подписки занято или нет входа: до модели не дошло, правка и попытка не тратятся (страница — «сбой», можно повторить);
 *  `otkaz_vne` — система изменила бы план вне выделенного больше допустимого: версии нет;
 *  `zhurnal` — журнал правки не записался: версии нет (условие владельца — «каждая правка логируется целиком»);
 *  `model` — ответ модели не разобран; `sbor` — сборка версии/3D не удалась (причина — в `detail`). */
export const OBLAST_FAIL_CODES = ["pozzhe", "otkaz_vne", "zhurnal", "model", "sbor"] as const;
export type OblastFailCode = (typeof OBLAST_FAIL_CODES)[number];

/** Понятная причина для страницы, по-русски и без слова «нейросеть» («система»). Неизвестный код → общая. null — причины нет (отмена, потеря аренды). */
export function prichinaOblast(code: string | null | undefined): string | null {
  switch (code) {
    case null: case undefined: case "": case "cancelled": case "lease_lost": return null;
    case "pozzhe": return "Система сейчас занята. Попробуйте чуть позже — правка не потрачена.";
    case "otkaz_vne": return "Система изменила бы план за пределами выделенного, поэтому исправление не принято. Планировка осталась прежней, правка не потрачена.";
    case "zhurnal": return "Не удалось сохранить запись об исправлении, поэтому оно не применено. Планировка осталась прежней, правка не потрачена.";
    case "model": return "Система не смогла разобрать свой ответ. Планировка осталась прежней, правка не потрачена.";
    case "stale": return "Пока шло исправление, планировка изменилась, поэтому оно не применено. Правка не потрачена.";
    case "timeout": return "Исправление заняло слишком много времени. Планировка осталась прежней, правка не потрачена.";
    default: return "Исправить не получилось. Планировка осталась прежней, правка не потрачена.";
  }
}

/** Файлы журнала К3 (`dorabotka_zhurnal.py`): имя — как на томе; допустимы только они (`SOSTAV.json` — опись размеров и sha256). */
export const ZHURNAL_FILE_RE = /^(?:0[1-8]-[a-z]+(?:-[a-z]+)*\.(?:json|txt|jpg|png|webp|bin)|SOSTAV\.json)$/;
export const ZHURNAL_FILES_MAX = 16;
export const ZHURNAL_FILE_MAX_BYTES = 24 * 1024 * 1024;
/** Тело загрузки журнала (JSON с base64): потолок всего запроса. */
export const ZHURNAL_BODY_MAX = 48 * 1024 * 1024;

const lease = { id: z.string(), attempt: z.number().int().positive(), leaseToken: z.string().min(16).max(64) };

/** Загрузка журнала правки на том сайта под текущей арендой: `files` — имя → base64 содержимого; номер правки сервер берёт из строки очереди. */
export const trialOblastZhurnalIn = z.object({
  ...lease,
  files: z.record(z.string().regex(ZHURNAL_FILE_RE), z.string()).refine((f) => Object.keys(f).length >= 2 && Object.keys(f).length <= ZHURNAL_FILES_MAX),
});
export type TrialOblastZhurnalIn = z.infer<typeof trialOblastZhurnalIn>;

/** Добавка к телу `…/rebuild/publish` для `oblast`: `plan` — план новой версии (plan.v1; сервер кладёт его файлом версии сам — номер версии знает только он),
 *  `zametki` — заметки слияния (до 4000 знаков, для разбора). `bundle` и `sha256` — как у прочих пересборок; `result` — новый `floorplanResult` задания. */
export const oblastPublishFields = {
  plan: z.record(z.string(), z.unknown()).optional(),
  zametki: z.string().max(4000).optional(),
};

/** Лёгкая часть ответа claim для `oblast`: всё остальное воркер берёт под своей арендой — `GET …/rebuild/<id>/oblast` (план, история), `…/input` (лист), `…/base` (тур). */
export type TrialOblastClaim = {
  /** Номер правки по заданию (1, 2…) — папка журнала `dorabotka/<NN>`. */
  nomer: number;
  /** Рамки как их выделил человек (1–5): `{n, uroven, oblast_m: {x1,y1,x2,y2} | "ves_plan"}` — формат `trialDorabotkaIn.oblasti`. */
  oblasti: unknown;
  /** Версия данных страницы, поверх которой правим (показанная). */
  bazaVersion: number;
};

/** Ответ `GET …/rebuild/<id>/oblast`. `istoriya` — прежние правки задания по порядку (готовые/принятые, не возвращённые и не отменённые) с журналом К3:
 *  `{nomer, ramki, vektor_do, vektor_posle}` — формат `istoriya_dlya_modeli`; журнала на томе нет — записи нет. */
export type TrialOblastInput = {
  ok: true;
  nomer: number;
  oblasti: unknown;
  bazaVersion: number;
  plan: unknown;
  istoriya: { nomer: number; ramki: unknown; vektor_do: unknown; vektor_posle: unknown }[];
  /** Подтверждённые правки человека к заданию (комнаты и проёмы) — те же, что получает перевыпуск (`GET reissue/<id>`): воркер накладывает их на новую сборку листа,
   *  правка человека сильнее прочитанного (иначе «Доработать» молча возвращает прочитанные имена, размеры и проёмы в пересобранных комнатах). Старый воркер поля не читает. */
  edits: TrialRoomEdit[];
  openingEdits: TrialOpeningEdit[];
};
