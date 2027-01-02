"use client";

// Общий шаг «Введите код» входа в кабинет (О3 · 034 плана Астры, Z3854). Без запросов, таймеров и своего состояния: всё приходит снаружи
// (состояние формы — `lib/lk/login-state.ts`, 031; поле — `components/lk/ui/Input.tsx`, 004), поэтому один и тот же шаг берут «Вход в кабинет» и «Вход в Админ».
// Смысл и слова — как шаг «код» в `components/lk/LoginForm.tsx`; сроки — как на сервере (`lib/lk/login-code.ts`): повтор — не чаще раза в 60 секунд
// (`TG_RESEND_SEC`, в форме `RESEND_SEC`), код живёт 10 минут и срабатывает один раз (`TG_CODE_MINUTES`). Тест сверяет обе цифры с серверными.
// Что решает шаг: ошибка поля — текст под полем; закрытый вход — плашка со временем и неактивные кнопки (не ошибка поля); ожидание — кнопка «Войти» крутится,
// повтор не нажать; повтор — обратный отсчёт, по нулю — кнопка «Отправить код ещё раз»; шесть цифр — отправка сразу, если запрос не в пути и вход открыт.

import type { ReactNode } from "react";
import { Button } from "@/components/base/buttons/button";
import { Input } from "@/components/lk/ui/Input";
import { loginView, type LoginState } from "@/lib/lk/login-state";
import { formatPhone, normalizePhone } from "@/lib/lk/phone";

/** Сколько минут живёт код из бота — как `TG_CODE_MINUTES` сервера. */
export const CODE_MINUTES = 10;
/** Цифр в коде. */
export const CODE_LENGTH = 6;

export const CODE_STEP_TEXT = {
  title: "Введите код из Телеграма",
  field: "Код из Телеграма или постоянный код",
  placeholder: "6 цифр",
  submit: "Войти",
  resend: "Отправить код ещё раз",
  changePhone: "Изменить номер",
  perm: "Войти постоянным кодом",
  openBot: "Открыть бота в Телеграме",
  blocked: (at: string) => `Слишком много попыток. Вход откроется в ${at}.`,
  resendWait: (sec: number) => `Отправить код ещё раз можно через ${sec}\u00A0с`,
  lifetime: `Он действует ${CODE_MINUTES} минут и сработает один раз.`,
} as const;

export type ResendRow = { kind: "wait"; seconds: number } | { kind: "button"; disabled: boolean };

export interface CodeStepModel {
  /** Текст ошибки поля; `null` — ошибки нет (закрытый вход ошибкой поля не считается). */
  error: string | null;
  blocked: boolean;
  busy: boolean;
  resend: ResendRow;
  submitDisabled: boolean;
  submitLoading: boolean;
}

/** Что показывать по состоянию формы. Чистая функция: время приходит параметром. */
export function codeStepModel(s: LoginState, now: number): CodeStepModel {
  const v = loginView(s, now);
  const blocked = v.view === "blocked";
  const busy = v.view === "waiting";
  // обратный отсчёт повтора идёт и под ошибкой поля (вид «ошибка» его перекрывает) — поэтому берём его из состояния, а не из вида
  const resend: ResendRow = s.resendIn > 0 ? { kind: "wait", seconds: s.resendIn } : { kind: "button", disabled: busy || blocked };
  return { error: v.view === "error" ? v.message : null, blocked, busy, resend, submitDisabled: blocked, submitLoading: busy };
}

/** Ввод в поле кода: только цифры, не больше шести; ушла ли отправка сама (шесть цифр, запрос не в пути, вход открыт). */
export function codeInput(raw: string, m: Pick<CodeStepModel, "busy" | "blocked">): { digits: string; autoSubmit: boolean } {
  const digits = raw.replace(/\D/g, "").slice(0, CODE_LENGTH);
  return { digits, autoSubmit: digits.length === CODE_LENGTH && !m.busy && !m.blocked };
}

export interface CodeStepProps {
  state: LoginState;
  /** Метка времени, мс («сейчас»). */
  now: number;
  /** Телефон, как ввели (показывается отформатированным, если распознан). */
  phoneText: string;
  /** Имя бота для текста, например «@имя_бота». */
  botLabel: string;
  /** Ссылка «Открыть бота»; `null` — кнопки нет. */
  botLink: string | null;
  /** Когда откроется вход, готовой строкой («14:35»); нужна при закрытом входе. */
  blockedAt: string;
  code: string;
  onCodeChange: (digits: string) => void;
  /** Отправить код на проверку (кнопка «Войти», Enter и шесть цифр). */
  onSubmit: (code: string) => void;
  onResend: () => void;
  onChangePhone: () => void;
  onPerm: () => void;
}

export function CodeStep(p: CodeStepProps): ReactNode {
  const m = codeStepModel(p.state, p.now);
  const phone = normalizePhone(p.phoneText);
  return (
    <form
      noValidate
      data-step="code"
      className="flex flex-col gap-5"
      onSubmit={(e) => {
        e.preventDefault();
        if (!m.submitDisabled && !m.busy) p.onSubmit(p.code);
      }}
    >
      <div>
        <div role="heading" aria-level={1} className="text-display-xs font-semibold text-primary">{CODE_STEP_TEXT.title}</div>
        <p className="mt-3 text-sm leading-6 text-tertiary">
          Мы отправили код в Телеграм (бот {p.botLabel}) на номер <span className="font-semibold text-secondary">{phone ? formatPhone(phone) : p.phoneText}</span>.{" "}
          {CODE_STEP_TEXT.lifetime} Не пришёл? Откройте бота: код и кнопка входа уже ждут в чате. Если бот попросит номер — нажмите «Поделиться номером». В это же поле подходит и постоянный код.
        </p>
      </div>
      {p.botLink && (
        <Button href={p.botLink} target="_blank" rel="noopener noreferrer" size="lg" color="secondary" className="w-full">{CODE_STEP_TEXT.openBot}</Button>
      )}
      <Input
        label={CODE_STEP_TEXT.field}
        type="text"
        autoComplete="one-time-code"
        inputMode="numeric"
        maxLength={CODE_LENGTH}
        placeholder={CODE_STEP_TEXT.placeholder}
        value={p.code}
        error={m.error === null ? undefined : <span role="alert">{m.error}</span>}
        onChange={(v) => {
          const r = codeInput(v, m);
          p.onCodeChange(r.digits);
          if (r.autoSubmit) p.onSubmit(r.digits);
        }}
        autoFocus
      />
      {m.blocked && (
        <p role="alert" className="rounded-lg border border-secondary bg-secondary px-3 py-2 text-sm font-medium text-primary">{CODE_STEP_TEXT.blocked(p.blockedAt)}</p>
      )}
      <Button type="submit" size="lg" color="primary" isLoading={m.submitLoading} isDisabled={m.submitDisabled} className="w-full">{CODE_STEP_TEXT.submit}</Button>
      <div className="flex flex-col">
        {m.resend.kind === "wait" ? (
          <p role="status" className="flex min-h-11 items-center justify-center text-sm text-secondary">{CODE_STEP_TEXT.resendWait(m.resend.seconds)}</p>
        ) : (
          <Button size="md" color="link-color" className="min-h-11 self-center" isDisabled={m.resend.disabled} onPress={p.onResend}>{CODE_STEP_TEXT.resend}</Button>
        )}
        <Button size="md" color="link-color" className="min-h-11 self-center" onPress={p.onChangePhone}>{CODE_STEP_TEXT.changePhone}</Button>
        <Button size="md" color="link-color" className="min-h-11 self-center" onPress={p.onPerm}>{CODE_STEP_TEXT.perm}</Button>
      </div>
    </form>
  );
}
