// /try С3 улучшатель: слова плашки и окна Э2 (RU/EN) и счёт времени. Свой файл слов, чтобы не трогать общий `i18n.ts` (план try-uluchshatel-01:
// плашка «План помечен как некачественный — улучшаем фото · идёт 0:40 · обычно до минуты», после 2 мин — «дольше обычного»; «не вышло» — причина словами).

import type { UluchshState, UluchshWhy } from "@/contracts/trial-uluchsh";
import type { TrialLang } from "@/lib/trial/i18n";

/** После этого — «дольше обычного» (перерисовка в пробе — ~45 с; совет 93 п.2). */
export const ULUCHSH_SLOW_SEC = 120;
/** Как часто страница спрашивает состояние, пока шаг идёт. */
export const ULUCHSH_POLL_MS = 5000;

const ru = {
  bad: "План помечен как некачественный",
  wait: "улучшаем фото", going: "идёт", usual: "обычно до минуты", slow: "дольше обычного",
  ok: "улучшили фото — читаем по улучшенному и исходному",
  fail: "улучшить не вышло", failTail: "строим по исходнику",
  off: "улучшатель выключен — строим по исходнику",
  look: "Посмотреть улучшенное", lookFail: "Посмотреть, что вышло",
  title: "Улучшенное фото плана",
  source: "Исходное", improved: "Улучшенное", noImage: "Картинки нет",
  zadanie: "Задание улучшателю", version: "версия md5",
  comment: "Комментарий для обучения", commentHint: "Что не так с улучшенным или с исходным — увидит агент разбора",
  save: "Сохранить", saving: "Сохраняем…", saved: "Сохранено", error: "Не сохранилось — попробуйте ещё раз", close: "Закрыть", full: "Открыть крупно",
  why: {
    chertezh: "схема не прошла проверку чертежа",
    oshibka: "сбой при перерисовке",
    potolok: "дневной потолок проверок исчерпан",
    limit: "лимит подписки — пауза",
    vremya: "не успели за 3 минуты",
  } satisfies Record<UluchshWhy, string>,
};
type Words = typeof ru;

const en: Words = {
  bad: "Plan marked as low quality",
  wait: "improving the photo", going: "running", usual: "usually under a minute", slow: "taking longer than usual",
  ok: "photo improved — reading the improved and the original",
  fail: "could not improve", failTail: "building from the original",
  off: "improver is off — building from the original",
  look: "View improved", lookFail: "View what came out",
  title: "Improved plan photo",
  source: "Original", improved: "Improved", noImage: "No image",
  zadanie: "Improver task", version: "version md5",
  comment: "Comment for training", commentHint: "What is wrong with the improved or the original — the review agent will see it",
  save: "Save", saving: "Saving…", saved: "Saved", error: "Not saved — please try again", close: "Close", full: "Open large",
  why: {
    chertezh: "the drawing failed the check",
    oshibka: "redraw error",
    potolok: "daily check cap reached",
    limit: "subscription limit — paused",
    vremya: "not ready within 3 minutes",
  },
};

export const uluchshWords = (lang: TrialLang): Words => (lang === "en" ? en : ru);

/** «0:40», «2:05», «12:00». */
export function elapsed(sec: number): string {
  const s = Math.max(0, Math.floor(sec));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/** Строка плашки: главная фраза и хвост. null — плашки нет (шага не было). */
export function bannerText(state: UluchshState | null, why: UluchshWhy | null, sec: number, lang: TrialLang): string | null {
  const w = uluchshWords(lang);
  if (state === null) return null;
  if (state === "wait") return `${w.bad} — ${w.wait} · ${w.going} ${elapsed(sec)} · ${sec >= ULUCHSH_SLOW_SEC ? w.slow : w.usual}`;
  if (state === "ok") return `${w.bad} — ${w.ok}`;
  if (state === "off") return `${w.bad} — ${w.off}`;
  return `${w.bad} — ${w.fail}: ${why ? w.why[why] : w.why.oshibka} — ${w.failTail}`;
}
