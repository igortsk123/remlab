"use client";

// Общий шаг «Подключите Телеграм-бота» входа в кабинет (О3 · 036 плана Астры, Z4043). Без запросов, таймеров и своего состояния: всё приходит снаружи
// (состояние формы — `lib/lk/login-state.ts`, 031), поэтому один и тот же шаг берут «Вход в кабинет» и «Вход в Админ». Смысл и слова — как шаг «bot» в `components/lk/LoginForm.tsx`.
// Что решает шаг: объясняет, зачем бот и что сделать (три действия); «Открыть бота» — только если есть ссылка; «Готово — получить код» просит код заново и неактивна
// при закрытом входе, а пока запрос в пути — крутится; ЗАПАСНОЙ способ «Войти постоянным кодом» и «Изменить номер» не отключаются никогда (ни при закрытом входе, ни при запросе) —
// человек, которому бот недоступен, не остаётся взаперти. Закрытый вход — плашка со временем (не ошибка); сбой запроса — строка ошибки.

import type { ReactNode } from "react";
import { Button } from "@/components/base/buttons/button";
import { loginView, type LoginState } from "@/lib/lk/login-state";

export const BOT_STEP_TEXT = {
  title: "Подключите Телеграм-бота",
  lead: "Один раз — чтобы бот знал, куда присылать коды. Номер в боте должен совпадать с тем, который вы дали нам.",
  steps: (botLabel: string): readonly string[] => [`Откройте в Телеграме бота ${botLabel}.`, "Нажмите «Start» (или «Запустить»).", "Нажмите «Поделиться номером»."],
  fallback: "Не получается или бота нет под рукой? Войдите постоянным кодом — бот для него не нужен.",
  openBot: "Открыть бота в Телеграме",
  submit: "Готово — получить код",
  changePhone: "Изменить номер",
  perm: "Войти постоянным кодом",
  blocked: (at: string) => `Слишком много попыток. Вход откроется в ${at}.`,
} as const;

export interface BotStepModel {
  /** Текст ошибки; `null` — ошибки нет (закрытый вход ошибкой не считается). */
  error: string | null;
  blocked: boolean;
  busy: boolean;
  submitDisabled: boolean;
  submitLoading: boolean;
  /** Запасные кнопки («Изменить номер», «Войти постоянным кодом») отключены? Всегда нет. */
  fallbackDisabled: false;
}

/** Что показывать по состоянию формы. Чистая функция: время приходит параметром. */
export function botStepModel(s: LoginState, now: number): BotStepModel {
  const v = loginView(s, now);
  const blocked = v.view === "blocked";
  const busy = v.view === "waiting";
  return { error: v.view === "error" ? v.message : null, blocked, busy, submitDisabled: blocked, submitLoading: busy, fallbackDisabled: false };
}

export interface BotStepProps {
  state: LoginState;
  /** Метка времени, мс («сейчас»). */
  now: number;
  /** Имя бота для текста, например «@имя_бота». */
  botLabel: string;
  /** Ссылка «Открыть бота»; `null` — кнопки нет. */
  botLink: string | null;
  /** Когда откроется вход, готовой строкой («14:35»); нужна при закрытом входе. */
  blockedAt: string;
  /** «Готово — получить код»: запросить код заново (Enter тоже). */
  onReady: () => void;
  onChangePhone: () => void;
  onPerm: () => void;
}

function StepNo({ n }: { n: number }): ReactNode {
  return (
    <span aria-hidden className="flex size-6 shrink-0 items-center justify-center rounded-full bg-brand-primary text-xs font-semibold text-brand-secondary">
      {n}
    </span>
  );
}

export function BotStep(p: BotStepProps): ReactNode {
  const m = botStepModel(p.state, p.now);
  return (
    <form
      noValidate
      data-step="bot"
      className="flex flex-col gap-5"
      onSubmit={(e) => {
        e.preventDefault();
        if (!m.submitDisabled && !m.busy) p.onReady();
      }}
    >
      <div>
        <div role="heading" aria-level={1} className="text-display-xs font-semibold text-primary">{BOT_STEP_TEXT.title}</div>
        <p className="mt-3 text-sm leading-6 text-tertiary">{BOT_STEP_TEXT.lead}</p>
      </div>
      <ol className="flex flex-col gap-3 text-sm text-secondary">
        {BOT_STEP_TEXT.steps(p.botLabel).map((t, i) => (
          <li key={t} className="flex gap-3"><StepNo n={i + 1} /><span>{t}</span></li>
        ))}
      </ol>
      <p className="text-sm text-tertiary">{BOT_STEP_TEXT.fallback}</p>
      {p.botLink && (
        <Button href={p.botLink} target="_blank" rel="noopener noreferrer" size="lg" color="secondary" className="w-full">{BOT_STEP_TEXT.openBot}</Button>
      )}
      {m.error && <p role="alert" className="-mt-3 text-sm font-medium text-error-primary">{m.error}</p>}
      {m.blocked && (
        <p role="alert" className="rounded-lg border border-secondary bg-secondary px-3 py-2 text-sm font-medium text-primary">{BOT_STEP_TEXT.blocked(p.blockedAt)}</p>
      )}
      <Button type="submit" size="lg" color="primary" isLoading={m.submitLoading} isDisabled={m.submitDisabled} className="w-full">{BOT_STEP_TEXT.submit}</Button>
      <div className="flex flex-col">
        <Button size="md" color="link-color" className="min-h-11 self-center" onPress={p.onChangePhone}>{BOT_STEP_TEXT.changePhone}</Button>
        <Button size="md" color="link-color" className="min-h-11 self-center" onPress={p.onPerm}>{BOT_STEP_TEXT.perm}</Button>
      </div>
    </form>
  );
}
