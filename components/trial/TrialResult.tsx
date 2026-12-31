"use client";

// Геометрия задания опубликована (план agent-trial-08: серый тур снят, итог пробы — `/try/<id>/tour/`, страница `/demo` под
// загруженный план): как только задание готово, страница сразу переходит в тур на том же языке (экрана «3D готово» нет,
// TG 6643), пока идёт переход — карточка хода. Кнопка появляется лишь как запасная, если переход не случился за 2,5 с. Сводку (сколько комнат, подтверждён ли
// масштаб) берём из результата (`app/api/trial/[id]/result/route.ts`, та же Zod-схема, что у прода); не загрузился —
// переходу это не мешает, тур покажет своё.

import { useEffect, useState } from "react";
import { AreasPlate } from "@/components/trial/AreasAsk";
import { SizesBox } from "@/components/trial/SizesBox";
import { WaitCard, type WaitStep } from "@/components/trial/WaitCard";
import l from "@/components/trial/landing.module.css";
import s from "@/components/trial/trial.module.css";
import { floorplanResult, type TrialJobView } from "@/contracts/trial";
import { textOf, tourHref, type TrialLang } from "@/lib/trial/i18n";
import { goToTour } from "@/lib/trial/tour-wait";
import { checkHref, deviationLine, okOwnerKey } from "@/lib/trial/owner-check";
import { editKeyOf } from "@/lib/trial/edit-key-browser";
import { clock, timer } from "@/lib/trial/steps";
import { sluzhebnyHref, sluzhebnyVisible } from "@/lib/trial/sluzhebny";
import { zhdiOff } from "@/lib/trial/zhdi-stranica";

/** Пауза перед переходом: видно, что все шаги готовы, и успеваешь прочесть плашку масштаба. */
export const OPEN_TOUR_DELAY_MS = 2500;

// scaleOk — масштаб не not_verified; scaleArea — он по общей площади (`area`): комнаты обставлены, размеры примерные — мягкая строка
type Summary = { rooms: number; scaleOk: boolean; scaleArea: boolean; dev: string | null };

// `k` — ключ агента: до «Подтвердить планировку» результат отдаётся только с ним (`lib/trial/buyer-gate.ts`, T-20261112-40)
function useSummary(id: string, version: number, k: string | null, lang: TrialLang): Summary | null {
  const [sum, setSum] = useState<Summary | null>(null);
  useEffect(() => {
    let alive = true;
    void (async () => {
      try {
        const q = k && /^[A-Za-z0-9_-]{22}$/.test(k) ? `?k=${k}` : "";
        const res = await fetch(`/api/trial/${encodeURIComponent(id)}/result${q}`, { cache: "no-store" });
        if (!res.ok) return;
        const r = floorplanResult.parse(((await res.json()) as { result?: unknown }).result);
        if (alive) setSum({ rooms: r.panels.reduce((n, p) => n + p.rooms.length, 0), scaleOk: r.scale.status !== "not_verified",
          scaleArea: r.scale.status === "area", dev: deviationLine(r.scale, lang) });
      } catch { /* сводки нет — карточка без неё */ }
    })();
    return () => { alive = false; };
  }, [id, version, k, lang]);
  return sum;
}

/** `workSec` — время работы системы (без времени у таблицы комнат); не передано — все секунды с загрузки. */
type Props = { id: string; job: TrialJobView; lang: TrialLang; steps: WaitStep[]; workSec?: number; refresh?: () => void };

export function TrialResult({ id, job, lang, steps, workSec, refresh }: Props) {
  const t = textOf(lang);
  // ключ правки агента едет из его ссылки `/try/<id>?k=…` в тур — без него «Обустроить» на странице нет (только просмотр)
  const k = editKeyOf(id);
  // путь Этажей по ссылке владельца (`?o=`, T-try-etazhi-1): вместо тура — страница проверки (итог читателя, лист, кнопки); остальным — тур как всегда
  const o = typeof window === "undefined" ? null : new URLSearchParams(window.location.search).get("o");
  const ownerCheck = job.reader === "etazhi" && okOwnerKey(o);
  const href = ownerCheck ? checkHref(id, o, k, lang) : `${tourHref(id, lang, k, "plan")}&staryj=1#plan`; // после загрузки — экран проверки планировки, как на сотне (staryj=1; владелец TG 7855/7856/7858); кнопка «Посмотреть планировку» открывает вкладку «Планировка» (владелец TG 5785, ❓14)
  const sum = useSummary(id, job.resultVersion, k, lang);
  // Р2-текст: размеров нет — у агента окошко «напишите размеры»; сам в тур не уводим (он пишет), кнопка «Открыть тур» остаётся.
  // Однажды показанное окошко не прячем, пока агент на странице (опрос мог сменить признак, а он уже печатает).
  const [asked, setAsked] = useState(false);
  const canAsk = !!k && /^[A-Za-z0-9_-]{22}$/.test(k) && (job.askSizes || job.listing !== null);
  if (canAsk && !asked) setAsked(true);
  // «Спросить площади» (план try-ploshchadi-01, экран г): площадей нет, а человек их не указал (пропустил или не успел ответить) — плашка с полем общей
  // площади вместо окошка «напишите размеры». Однажды показанную не прячем: после «Уточнить» в ней идёт ход пересчёта (`job.listing`).
  const [plated, setPlated] = useState(false);
  const plateNow = !!k && /^[A-Za-z0-9_-]{22}$/.test(k) && job.ask !== null && job.ask.answered !== "sent" && !!sum && !sum.scaleOk;
  if (plateNow && !plated) setPlated(true);
  const ask = asked || canAsk || plated;
  // «Служебный режим» (кнопка у каждого риелтора /try): после готовности экран не держим (владелец 17.12, TG 6643, директор) — кнопка живёт на карточке хода
  // (`TrialStatus`), а здесь появляется лишь вместе с запасной кнопкой, если переход не случился.
  const hold = sluzhebnyVisible(job.reader, o);
  // Готово → переходим сразу, экрана «3D готово» нет (владелец 17.12, TG 6641/6643): пока идёт переход, остаётся карточка хода.
  // Исключение — задание с вопросом о площадях: пока сводка не пришла, неизвестно, нужна ли плашка, — ждём её (но не дольше OPEN_TOUR_DELAY_MS).
  const waitSum = !!k && /^[A-Za-z0-9_-]{22}$/.test(k) && job.ask !== null && job.ask.answered !== "sent" && !sum;
  const [late, setLate] = useState(false);
  useEffect(() => {
    if (ask) return;
    let alive = true;
    const go = setTimeout(() => void goToTour(href, () => alive, (h) => window.location.replace(h)), waitSum ? OPEN_TOUR_DELAY_MS : 0);
    const spare = setTimeout(() => setLate(true), OPEN_TOUR_DELAY_MS);
    return () => { alive = false; clearTimeout(go); clearTimeout(spare); };
  }, [href, ask, waitSum]);
  const opening = !ask && !late; // переход идёт: ни «3D готово», ни кнопок, ни «Открываем…»
  useEffect(() => { if (!opening) zhdiOff(); }, [opening]); // Z49: при переходе заглушка «Пожалуйста, подождите…» держится до тура; страница осталась — снимаем

  const worked = workSec ?? job.elapsedSec;
  const note = [t.done.readyIn(clock(worked)), sum?.rooms ? t.done.rooms(sum.rooms) : null].filter(Boolean).join(" · ");
  return (
    <WaitCard text={t.wait} title={opening ? undefined : t.done.title} heading testId="trial-done" timer={timer(worked)} progress={1} note={note} steps={steps}>
      {!ask && sum && !sum.scaleOk ? <p className={s.warn}><b>{t.done.scaleTitle}</b> {t.done.scaleText}</p> : null}
      {!ask && sum?.scaleArea ? <p className={s.note} data-testid="trial-scale-area">{t.done.scaleArea}</p> : null}
      {!ask && sum?.dev ? <p className={s.note} data-testid="trial-deviation">{sum.dev}</p> : null}
      {plated && k ? <AreasPlate id={id} k={k} lang={lang} job={job} onSent={refresh} />
        : ask && k ? <SizesBox id={id} k={k} lang={lang} job={job} onSent={refresh} /> : hold || opening ? null : <div className={l.ready} role="status"><b>{ownerCheck ? "Открываю страницу проверки…" : t.done.opening}</b></div>}
      {opening ? null : <a className={`${l.btn} ${l.btnPrimary}`} href={href} data-testid="trial-open-tour">{ownerCheck ? "Страница проверки" : t.done.open}</a>}
      {hold && !opening ? <a className={s.staffLink} href={sluzhebnyHref(id, k)} data-testid="trial-staff">{t.done.staff}</a> : null}
    </WaitCard>
  );
}
