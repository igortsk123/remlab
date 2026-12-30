"use client";

// Страница задания пробы `/try/<id>` (план agent-trial-01, T-C): вид — блок «waiting» лендинга (`WaitCard`), шаги и таймер
// от загрузки, очередь и «машина занята», ошибка с понятным текстом; геометрия опубликована — переход в тур (`TrialResult`).
// Состояния: loading / error+retry / нет такого / снят по сроку / очередь / идёт / не удалось / готово. Все тексты — на
// языке страницы (план agent-trial-08, П).

import Link from "next/link";
import { ManualCopyField, useCopyText } from "@/components/ui/ManualCopy";
import { useEffect, useState } from "react";
import { AreasAsk } from "@/components/trial/AreasAsk";
import { KomnatyList } from "@/components/trial/KomnatyList";
import { KomnatyTable } from "@/components/trial/KomnatyTable";
import { NotPlanCard } from "@/components/trial/NotPlanCard";
import { TrialResult } from "@/components/trial/TrialResult";
import { editKeyOf } from "@/lib/trial/edit-key-browser";
import { useElapsed, useFileName, useTableMark, useTrialJob } from "@/components/trial/useTrialJob";
import { WaitCard, type WaitStep } from "@/components/trial/WaitCard";
import l from "@/components/trial/landing.module.css";
import s from "@/components/trial/trial.module.css";
import { askOpen } from "@/lib/trial/areas-form";
import { docOfKvartira, kvartiryOf } from "@/lib/trial/komnaty-kvartiry";
import { okOwnerKey, viewer3dHref, viewerKeyHref } from "@/lib/trial/owner-check";
import { sluzhebnyHref, sluzhebnyVisible } from "@/lib/trial/sluzhebny";
import { textOf, withLang, type TrialLang, type TrialText } from "@/lib/trial/i18n";
import { zhdiOff } from "@/lib/trial/zhdi-stranica";
import { clock, errorText, failPart, geometryReady, planBuilt, progressOf, stepsOf, timer, tourMissing, waitingNote, workSec, type JobLike } from "@/lib/trial/steps";

// `staff` — адрес кнопки «Служебный режим» (TG 2363): у задания Этажей без тура страницы итога нет, а владельцу страница проверки нужна именно тогда
function Message({ t, lang, title, text, retry, staff, plan }: { t: TrialText["msg"]; lang: TrialLang; title: string; text: string; retry?: () => void; staff?: { href: string; label: string }; plan?: string }) {
  return (
    <div className={`${l.card} ${l.wait} ${s.msgCard}`} role="status">
      <h1 className={s.msgTitle}>{title}</h1>
      <p className={s.note}>{text}</p>
      <div className={l.links} style={{ marginTop: 12 }}>
        {plan ? <a className={`${l.btn} ${l.btnPrimary}`} href={plan} target="_blank" rel="noopener noreferrer" data-testid="trial-plan-kept">{t.planLink}</a> : null}
        {retry ? <button className={`${l.btn} ${l.btnPrimary}`} type="button" onClick={retry}>{t.tryAgain}</button> : null}
        <Link className={`${l.btn} ${retry || plan ? l.btnSecondary : l.btnPrimary}`} href={withLang("/try", lang)}>{t.upload}</Link>
      </div>
      {staff ? <a className={s.staffLink} href={staff.href} data-testid="trial-staff">{staff.label}</a> : null}
    </div>
  );
}

export function jobSteps(job: JobLike, lang: TrialLang, fileName?: string, markSec?: number | null): WaitStep[] {
  return stepsOf(job, lang, markSec).map((st) => ({
    key: st.key, title: st.title, state: st.state,
    sub: st.key === "received" ? fileName : st.sub,
    at: st.atSec !== null ? clock(st.atSec) : st.state === "run" ? "…" : undefined,
  }));
}

function KeepLink({ t }: { t: TrialText["wait"] }) {
  const url = typeof window === "undefined" ? "" : window.location.href;
  const { copy, manual, closeManual } = useCopyText();
  return (
    <div className={l.mail}>
      <b>{t.keepTitle}</b>
      <p>{t.keepText}</p>
      <div className={l.mailRow}>
        <span className={l.url}>{url.replace(/^https?:\/\//, "")}</span>
        <button className={`${l.btn} ${l.btnSecondary}`} type="button" onClick={() => void copy(url, "keep")}>{t.copy}</button>
      </div>
      {manual && <ManualCopyField text={manual.text} label={url.replace(/^https?:\/\//, "")} onClose={closeManual} />}
    </div>
  );
}

function Body({ id, lang }: { id: string; lang: TrialLang }) {
  const t = textOf(lang);
  const { state, offline, retry } = useTrialJob(id);
  // Э2, несколько квартир на листе: выбор квартиры — здесь, один на лист (кружки) и таблицу; undefined — ещё не нажимали (квартира воркера)
  const [apt, setApt] = useState<number | null | undefined>(undefined);
  const elapsed = useElapsed(state);
  const fileName = useFileName(id);
  const mark = useTableMark(id, state);
  const m = { t: t.msg, lang };
  // Z49: заглушка «Пожалуйста, подождите…» (см. `zhdi-stranica.ts`) уходит, когда страница остаётся; при переходе в тур её снимает/держит `TrialResult`
  const ownerQ = typeof window === "undefined" ? null : new URLSearchParams(window.location.search).get("o");
  const leaves = state.kind === "ok" && (geometryReady(state.job) || (state.job.reader === "etazhi" && state.job.status === "done" && okOwnerKey(ownerQ)));
  const stays = state.kind !== "loading" && !leaves;
  useEffect(() => { if (stays) zhdiOff(); }, [stays]);
  if (state.kind === "loading") return <div className={`${l.card} ${l.wait} ${s.msgCard}`} role="status"><p className={s.note}>{t.wait.loading}</p></div>;
  if (state.kind === "error") return <Message {...m} title={t.msg.errorTitle} text={t.msg.errorText} retry={retry} />;
  if (state.kind === "missing") return <Message {...m} title={t.msg.missingTitle} text={t.msg.missingText} />;
  if (state.kind === "expired") return <Message {...m} title={t.msg.expiredTitle} text={t.msg.expiredText} />;
  const { job } = state;
  // путь Этажей по ссылке владельца (`?o=`): готовое задание ведёт на страницу проверки и БЕЗ 3D — итог читателя нужен именно тогда, когда тура не вышло
  const owner = typeof window === "undefined" ? null : new URLSearchParams(window.location.search).get("o");
  const steps = jobSteps(job, lang, fileName, mark);
  const worked = workSec(job, job.elapsedSec, mark);   // готовое задание: время работы системы, без времени у таблицы
  if (job.reader === "etazhi" && job.status === "done" && okOwnerKey(owner)) return <TrialResult id={id} job={job} lang={lang} steps={steps} workSec={worked} refresh={retry} />;
  if (geometryReady(job)) return <TrialResult id={id} job={job} lang={lang} steps={steps} workSec={worked} refresh={retry} />;
  const kk = editKeyOf(id);
  const staff = sluzhebnyVisible(job.reader, owner) ? { href: sluzhebnyHref(id, kk), label: t.done.staff } : undefined;
  if (tourMissing(job)) return <Message {...m} title={t.msg.failedTitle} text={t.msg.noTourText} staff={staff} />;
  if (job.status === "failed" || job.status === "cancelled") {
    const plan = job.status === "failed" && failPart(job.errorCode, job.stage) === "plan";   // упало до готовой планировки — про 3D не пишем
    // Z120: упало ПОСЛЕ готовой планировки и она лежит на сервере — «Посмотреть планировку» (по ключу правки загрузившего или владельца); 3D не вышло — так и пишем
    const origin = typeof window === "undefined" ? "" : window.location.origin;
    const showPlan = job.status === "failed" && job.planReady && planBuilt(job.errorCode, job.stage) && origin;
    const planHref = !showPlan ? undefined : okOwnerKey(owner) ? viewer3dHref(origin, id, owner as string, lang) : /^[A-Za-z0-9_-]{22}$/.test(kk ?? "") ? viewerKeyHref(origin, id, kk as string, lang) : undefined;
    const text = job.status === "cancelled" ? t.msg.cancelledText : planHref && failPart(job.errorCode, job.stage) !== "check" ? t.msg.planReadyText : errorText(job.errorCode, lang, job.stage);
    return <Message {...m} title={plan ? t.msg.planFailedTitle : t.msg.failedTitle} text={text} plan={planHref} />;
  }
  // «Спросить площади» (план try-ploshchadi-01): вопрос читателя подписей — карточкой над ожиданием; ключ правки — из ссылки агента
  const k = editKeyOf(id);
  // С1 (план try-skvoznoy-02): Э2 — таблица комнат ждёт «Далее» загрузившего (таблицу сервер отдаёт только с его ключом); Э3 — «Строим план»
  const km = job.komnaty;
  if (km?.state === "wait" && km.doc && k) {
    // T-try-ne-plan: «не план» (код листа И читатель) — вместо таблицы экран отказа с выбором (текст владельца TG 2253)
    if (km.doc.refusal) return <NotPlanCard id={id} k={k} lang={lang} onDone={retry} />;
    const vybrana = apt === undefined ? (kvartiryOf(km.doc)?.def ?? null) : apt;   // стык router-2: кружки листа — той же квартиры, что таблица
    return <><KomnatyList id={id} k={k} lang={lang} doc={docOfKvartira(km.doc, vybrana)} /><KomnatyTable id={id} k={k} lang={lang} doc={km.doc} apt={vybrana} onApt={setApt} onDone={retry} /></>;
  }
  const question = job.ask && k && askOpen(job, k) ? <AreasAsk id={id} k={k} lang={lang} ask={job.ask} onDone={retry} /> : null;
  const note = km?.state === "wait" ? t.komnaty.waitingNote : km?.state === "go" ? (km.auto ? t.komnaty.buildingNoteAuto : t.komnaty.buildingNote) : waitingNote(job, lang);
  return (
    <>
      {question}
      <WaitCard text={t.wait} live timer={timer(workSec(job, elapsed, mark))} progress={progressOf(job)} note={note} steps={steps}
        title={km?.state === "go" ? (km.auto ? t.komnaty.buildingAuto : t.komnaty.building) : undefined} heading={km?.state === "go" || undefined}>
        {offline ? (
          <p className={s.offline}>{t.wait.offline} <button className={s.linkBtn} type="button" onClick={retry}>{t.wait.retryNow}</button></p>
        ) : null}
        <KeepLink t={t.wait} />
        {staff ? <a className={s.staffLink} href={staff.href} data-testid="trial-staff">{staff.label}</a> : null}
      </WaitCard>
    </>
  );
}

export function TrialStatus({ id, lang }: { id: string; lang: TrialLang }) {
  return (
    <section className={s.page}>
      <div className={l.wrap}><Body id={id} lang={lang} /></div>
    </section>
  );
}
