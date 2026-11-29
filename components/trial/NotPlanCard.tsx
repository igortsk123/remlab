"use client";

// Экран отказа «не план» (T-try-ne-plan; текст и кнопки — владелец TG 2253): код листа и читатель оба сказали «не план». Кнопки: «Загрузить другой» (форма
// загрузки) и «Всё равно попробовать» — один раз на задание: это то же «Далее» экрана Э2 без правок (`POST /api/trial/<id>/komnaty`, ключ `k` из ссылки),
// задание идёт обычным путём, воркер пишет в журнал «не план, попробовал». Повторно нажать нельзя: после «Далее» задание уже не ждёт.

import Link from "next/link";
import { useRef, useState } from "react";
import { newRequestId } from "@/components/trial/SizesBox";
import l from "@/components/trial/landing.module.css";
import s from "@/components/trial/trial.module.css";
import { textOf, withLang, type TrialLang } from "@/lib/trial/i18n";

type Props = { id: string; k: string; lang: TrialLang; onDone?: () => void };

export function NotPlanCard({ id, k: key, lang, onDone }: Props) {
  const t = textOf(lang).notPlan;
  const rid = useRef<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  async function anyway() {
    if (busy) return;
    rid.current ??= newRequestId();
    setBusy(true); setErr(null);
    try {
      const res = await fetch(`/api/trial/${encodeURIComponent(id)}/komnaty`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ k: key, request_id: rid.current, pravki: [] }),
      });
      if (res.ok) { onDone?.(); return; }
      setErr(res.status === 403 ? t.forbidden : res.status === 409 ? t.gone : t.error);
    } catch {
      setErr(t.error);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className={`${l.card} ${s.askCard}`} data-testid="trial-not-plan" role="status">
      <h1 className={s.askTitle}>{t.title}</h1>
      <p className={s.askLead}>{t.text}</p>
      {err ? <p className={s.sizesErr} role="alert">{err}</p> : null}
      <div className={s.askActions}>
        <Link className={`${l.btn} ${l.btnPrimary}`} href={withLang("/try", lang)} data-testid="not-plan-other">{t.other}</Link>
        <button className={`${l.btn} ${l.btnSecondary}`} type="button" disabled={busy} onClick={() => void anyway()} data-testid="not-plan-anyway">
          {busy ? t.sending : t.anyway}
        </button>
      </div>
    </div>
  );
}
