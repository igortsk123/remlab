"use client";

// Общий шаг «Вход постоянным кодом» входа в кабинет (О3 · 035 плана Астры, Z4042). Без запросов, таймеров и своего состояния: всё приходит снаружи
// (состояние формы — `lib/lk/login-state.ts`, 031; поле — `components/lk/ui/Input.tsx`, 004), поэтому один и тот же шаг берут «Вход в кабинет» и «Вход в Админ».
// Смысл и слова — как шаг «perm» в `components/lk/LoginForm.tsx`: телефон и постоянный код из 6 цифр, бот не нужен.
// Что решает шаг (главное — не слать лишних запросов при переключении способов входа):
//  • «Получить код в Телеграме» только переключает шаг (`onGetTg`) — запроса кода не шлёт; кнопки нет, если бота нет (`botOff`) — переключаться некуда;
//  • отправка (кнопка «Войти», Enter, шесть цифр) уходит только при верном телефоне и шести цифрах, не в пути другого запроса и при открытом входе;
//    неверный ввод — `onInvalid(ключ ошибки)` без запроса; шесть цифр сами отправляются, только если телефон уже верный;
//  • ошибка телефона — под полем телефона, остальные — под полем кода; закрытый вход — плашка со временем и неактивная «Войти» (не ошибка поля),
//    переключение способа при этом доступно: оно ничего не отправляет.

import type { ReactNode } from "react";
import { Button } from "@/components/base/buttons/button";
import { Input } from "@/components/lk/ui/Input";
import { loginView, type LoginErrorKey, type LoginState } from "@/lib/lk/login-state";
import { formatPhone, normalizePhone } from "@/lib/lk/phone";

/** Цифр в постоянном коде (как в коде из бота). */
export const PERM_CODE_LENGTH = 6;

export const PERM_STEP_TEXT = {
  title: "Вход постоянным кодом",
  lead: "Телефон и постоянный код из 6 цифр, который вам выдали. Бот не нужен.",
  botOff: "Код из Телеграма пока не подключён — войдите постоянным кодом.",
  phone: "Телефон",
  phonePlaceholder: "+7 900 123-45-67",
  code: "Постоянный код",
  codePlaceholder: "6 цифр",
  submit: "Войти",
  getTg: "Получить код в Телеграме",
  noAccess: "Нет доступа?",
  writeUs: "Написать нам",
  askConnect: "Попросите, чтобы вам подключили телефон.",
  blocked: (at: string) => `Слишком много попыток. Вход откроется в ${at}.`,
} as const;

/** Ошибки, которые относятся к полю телефона; остальные — к полю постоянного кода. */
const PHONE_ERRORS: readonly LoginErrorKey[] = ["emptyPhone", "badPhone"];

export interface PermStepModel {
  /** Ошибка под полем телефона; `null` — нет. */
  phoneError: string | null;
  /** Ошибка под полем кода; `null` — нет (закрытый вход ошибкой поля не считается). */
  codeError: string | null;
  blocked: boolean;
  busy: boolean;
  submitDisabled: boolean;
  submitLoading: boolean;
  /** Показать «Получить код в Телеграме»: только пока бот подключён. */
  showGetTg: boolean;
}

/** Что показывать по состоянию формы. Чистая функция: время приходит параметром. */
export function permStepModel(s: LoginState, now: number, botOff: boolean): PermStepModel {
  const v = loginView(s, now);
  const blocked = v.view === "blocked";
  const busy = v.view === "waiting";
  const message = v.view === "error" ? v.message : null;
  const onPhone = v.view === "error" && PHONE_ERRORS.includes(v.error);
  return { phoneError: onPhone ? message : null, codeError: onPhone ? null : message, blocked, busy, submitDisabled: blocked, submitLoading: busy, showGetTg: !botOff };
}

/** Можно ли слать: `null` — да; иначе ключ ошибки поля (запрос не уходит). Те же правила, что в форме входа и в `reduceLogin`. */
export function permProblem(phoneText: string, code: string): LoginErrorKey | null {
  if (phoneText.trim() === "") return "emptyPhone";
  if (!normalizePhone(phoneText)) return "badPhone";
  const c = code.trim();
  if (c === "") return "emptyCode";
  if (!/^\d{6}$/.test(c)) return "badCode";
  return null;
}

/** Ввод в поле кода: только цифры, не больше шести; ушла ли отправка сама (шесть цифр, телефон верный, запрос не в пути, вход открыт). */
export function permCodeInput(raw: string, phoneText: string, m: Pick<PermStepModel, "busy" | "blocked">): { digits: string; autoSubmit: boolean } {
  const digits = raw.replace(/\D/g, "").slice(0, PERM_CODE_LENGTH);
  return { digits, autoSubmit: digits.length === PERM_CODE_LENGTH && normalizePhone(phoneText) !== null && !m.busy && !m.blocked };
}

export interface PermStepProps {
  state: LoginState;
  /** Метка времени, мс («сейчас»). */
  now: number;
  /** Бота нет («бот выключен»): сверху пояснение, «Получить код в Телеграме» не показывается. */
  botOff: boolean;
  phoneText: string;
  onPhoneChange: (text: string) => void;
  code: string;
  onCodeChange: (digits: string) => void;
  /** Отправить на проверку (кнопка «Войти», Enter и шесть цифр) — только когда ввод верный, вход открыт и запроса в пути нет. */
  onSubmit: (phoneText: string, code: string) => void;
  /** Ввод неверный: запроса нет, форма покажет ошибку поля. */
  onInvalid: (key: LoginErrorKey) => void;
  /** «Получить код в Телеграме»: только перейти на шаг телефона, без запроса. */
  onGetTg: () => void;
  /** Почта для «Написать нам»; `null` — вместо ссылки просьба подключить телефон. */
  contact: string | null;
  /** Когда откроется вход, готовой строкой («14:35»); нужна при закрытом входе. */
  blockedAt: string;
}

export function PermanentStep(p: PermStepProps): ReactNode {
  const m = permStepModel(p.state, p.now, p.botOff);
  const send = (code: string): void => {
    const bad = permProblem(p.phoneText, code);
    if (bad) p.onInvalid(bad);
    else p.onSubmit(p.phoneText, code.trim());
  };
  return (
    <form
      noValidate
      data-step="perm"
      className="flex flex-col gap-5"
      onSubmit={(e) => {
        e.preventDefault();
        if (!m.submitDisabled && !m.busy) send(p.code);
      }}
    >
      <div>
        <div role="heading" aria-level={1} className="text-display-xs font-semibold text-primary">{PERM_STEP_TEXT.title}</div>
        <p className="mt-3 text-sm leading-6 text-tertiary">{PERM_STEP_TEXT.lead}</p>
      </div>
      {p.botOff && <p role="status" className="rounded-lg border border-secondary bg-secondary px-3 py-2 text-sm text-secondary">{PERM_STEP_TEXT.botOff}</p>}
      <Input
        label={PERM_STEP_TEXT.phone}
        type="tel"
        autoComplete="tel"
        inputMode="tel"
        placeholder={PERM_STEP_TEXT.phonePlaceholder}
        value={p.phoneText}
        invalid={m.phoneError !== null || m.codeError !== null}   // как в прежней форме: при ошибке красными оба поля, сообщение одно
        error={m.phoneError === null ? undefined : <span role="alert">{m.phoneError}</span>}
        onChange={(v) => p.onPhoneChange(v)}
        onBlur={() => {
          const n = normalizePhone(p.phoneText);
          if (n) p.onPhoneChange(formatPhone(n));
        }}
        autoFocus
      />
      <Input
        label={PERM_STEP_TEXT.code}
        type="password"
        autoComplete="current-password"
        inputMode="numeric"
        maxLength={PERM_CODE_LENGTH}
        placeholder={PERM_STEP_TEXT.codePlaceholder}
        value={p.code}
        invalid={m.phoneError !== null || m.codeError !== null}
        error={m.codeError === null ? undefined : <span role="alert">{m.codeError}</span>}
        onChange={(v) => {
          const r = permCodeInput(v, p.phoneText, m);
          p.onCodeChange(r.digits);
          if (r.autoSubmit) send(r.digits);
        }}
      />
      {m.blocked && (
        <p role="alert" className="rounded-lg border border-secondary bg-secondary px-3 py-2 text-sm font-medium text-primary">{PERM_STEP_TEXT.blocked(p.blockedAt)}</p>
      )}
      <Button type="submit" size="lg" color="primary" isLoading={m.submitLoading} isDisabled={m.submitDisabled} className="w-full">{PERM_STEP_TEXT.submit}</Button>
      {m.showGetTg && (
        <Button size="md" color="link-color" className="min-h-11 self-center" onPress={p.onGetTg}>{PERM_STEP_TEXT.getTg}</Button>
      )}
      <p className="text-center text-sm text-tertiary">
        {PERM_STEP_TEXT.noAccess}{" "}
        {p.contact ? (
          <a href={`mailto:${p.contact}?subject=${encodeURIComponent("Доступ к кабинету RemLab")}`} className="font-semibold text-brand-secondary outline-focus-ring hover:underline focus-visible:outline-2">{PERM_STEP_TEXT.writeUs}</a>
        ) : (
          <span>{PERM_STEP_TEXT.askConnect}</span>
        )}
      </p>
    </form>
  );
}
