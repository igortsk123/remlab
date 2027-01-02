"use client";

// Общий шаг «Телефон» входа (О3 · 033 плана Астры, Z3853): одно поле номера, кнопка «Получить код в Телеграме», ожидание ответа, закрытый вход, ошибка поля,
// ссылки «Войти постоянным кодом» и «Вход для партнёров / администратора». Один и тот же шаг для кабинета партнёра и для «Админ» (`admin`): различаются два текста и ссылка.
// Шаг ничего не хранит и никуда не ходит: состояние — `LoginState` из `lib/lk/login-state.ts` (031, Z2845), «сейчас» и введённый номер передаёт родитель,
// запрос кода и переходы делает родитель (`onSubmit`, `onPermanent`). Поэтому при возврате с шага кода («Изменить номер») номер остаётся в поле — он живёт у родителя.
// Поле — общее `components/lk/ui/Input` (К3, 004, Z3172). Тексты ошибок поля — `LOGIN_ERRORS` (те же слова, что в `LoginForm.tsx`); пока `LoginForm` шаг не подключён (это 037).

import type { ReactElement } from "react";
import { Button } from "@/components/base/buttons/button";
import { Input } from "@/components/lk/ui/Input";
import { loginView, type LoginState } from "@/lib/lk/login-state";
import { formatPhone, normalizePhone } from "@/lib/lk/phone";
import { cx } from "@/utils/cx";

/** Слова шага; ошибки поля — в `LOGIN_ERRORS`. */
export const PHONE_STEP_TEXT = {
  partner: { title: "Вход в кабинет партнёра", lead: "Введите номер телефона, который вы дали нам при подключении, — пришлём код в Телеграм. Пароль не нужен." },
  admin: { title: "Вход в «Админ»", lead: "Введите номер телефона администратора — пришлём код в Телеграм. Ключ и пароль не нужны." },
  label: "Телефон",
  placeholder: "+7 900 123-45-67",
  submit: "Получить код в Телеграме",
  sending: "Отправляем…",
  permanent: "Войти постоянным кодом",
  otherPartner: "Вход для партнёров",
  otherAdmin: "Вход для администратора",
  noAccess: "Попросите, чтобы вам подключили телефон.",
  noAccessAsk: "Нет доступа?",
  noAccessWrite: "Написать нам",
  blocked: (at: string) => `Слишком много попыток. Вход откроется в ${at}.`,
} as const;

/** «14:35» по часам браузера — как в форме входа. */
export const clock = (ms: number): string => new Date(ms).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });

/** Номер после ухода из поля: распознанный — одним видом «+7 900 123-45-67», остальное не трогаем (пусть человек дописывает). */
export function phoneAfterBlur(text: string): string {
  const p = normalizePhone(text);
  return p ? formatPhone(p) : text;
}

/** Что показывает шаг при данном состоянии: всё решается здесь, разметка только рисует. */
export interface PhoneStepModel {
  title: string;
  lead: string;
  /** Подпись на кнопке: «Получить код в Телеграме» или, пока идёт запрос, «Отправляем…». */
  buttonLabel: string;
  /** Запрос ушёл — на кнопке значок ожидания, поле только для чтения, повторная отправка не уходит. */
  waiting: boolean;
  /** Вход закрыт — кнопка неактивна, вместо ошибки плашка со временем. */
  blocked: boolean;
  /** Ошибка поля (текст) или `null`. Закрытый вход ошибкой поля не считается. */
  error: string | null;
  /** Плашка «Слишком много попыток. Вход откроется в 14:35.» или `null`. */
  plate: string | null;
  otherHref: string;
  otherLabel: string;
}

export function phoneStepModel(state: LoginState, now: number, admin = false): PhoneStepModel {
  const v = loginView(state, now);
  const t = admin ? PHONE_STEP_TEXT.admin : PHONE_STEP_TEXT.partner;
  const blocked = v.view === "blocked";
  const waiting = v.view === "waiting";
  return {
    title: t.title,
    lead: t.lead,
    buttonLabel: waiting ? PHONE_STEP_TEXT.sending : PHONE_STEP_TEXT.submit,
    waiting,
    blocked,
    error: v.view === "error" ? v.message : null,
    plate: blocked && state.blockedUntil !== null ? PHONE_STEP_TEXT.blocked(clock(state.blockedUntil)) : null,
    otherHref: admin ? "/lk/vhod" : "/admin/vhod",
    otherLabel: admin ? PHONE_STEP_TEXT.otherPartner : PHONE_STEP_TEXT.otherAdmin,
  };
}

export interface PhoneStepProps {
  /** Вход в «Админ» (другие два текста и ссылка на вход партнёров). */
  admin?: boolean;
  /** Состояние формы из `reduceLogin`. */
  state: LoginState;
  /** Миллисекунды «сейчас» (`Date.now()` у родителя); от них зависит, закрыт ли ещё вход. */
  now: number;
  /** Введённый номер — хранит родитель, поэтому он не пропадает при возврате на шаг. */
  phoneText: string;
  onPhoneChange: (text: string) => void;
  /** Уход из поля: родитель ставит `phoneAfterBlur(phoneText)`. */
  onPhoneBlur?: () => void;
  /** «Получить код в Телеграме» и Enter в поле. */
  onSubmit: () => void;
  /** «Войти постоянным кодом». */
  onPermanent: () => void;
  /** Почта для «Нет доступа? Написать нам»; нет — просьба подключить телефон. */
  contact?: string | null;
  className?: string;
}

const LINK = "font-semibold text-brand-secondary outline-focus-ring hover:underline focus-visible:outline-2";

export function PhoneStep({ admin = false, state, now, phoneText, onPhoneChange, onPhoneBlur, onSubmit, onPermanent, contact = null, className }: PhoneStepProps): ReactElement {
  const m = phoneStepModel(state, now, admin);
  return (
    <form
      noValidate
      className={cx("flex flex-col gap-5", className)}
      data-step="phone"
      onSubmit={(e) => {
        e.preventDefault();
        if (m.waiting || m.blocked) return;   // пока запрос идёт или вход закрыт — второй запрос не уходит
        onSubmit();
      }}
    >
      <div>
        <div role="heading" aria-level={1} className="text-display-xs font-semibold text-primary">{m.title}</div>
        <p className="mt-3 text-sm leading-6 text-tertiary">{m.lead}</p>
      </div>
      <Input
        label={PHONE_STEP_TEXT.label}
        type="tel"
        autoComplete="tel"
        inputMode="tel"
        placeholder={PHONE_STEP_TEXT.placeholder}
        value={phoneText}
        onChange={onPhoneChange}
        onBlur={onPhoneBlur}
        isReadOnly={m.waiting}
        error={m.error === null ? undefined : <p role="alert">{m.error}</p>}   // именно <p role="alert">: так было в прежней форме и так её ищет e2e (одна строка ошибки под полем)
        autoFocus
      />
      {m.plate && (
        <p role="alert" className="rounded-lg border border-secondary bg-secondary px-3 py-2 text-sm font-medium text-primary">
          {m.plate}
        </p>
      )}
      <Button type="submit" size="lg" color="primary" isLoading={m.waiting} showTextWhileLoading isDisabled={m.blocked} className="w-full">
        {m.buttonLabel}
      </Button>
      <Button size="md" color="link-color" className="min-h-11 self-center" onPress={onPermanent}>{PHONE_STEP_TEXT.permanent}</Button>
      <p className="text-center text-sm text-tertiary">
        {PHONE_STEP_TEXT.noAccessAsk}{" "}
        {contact ? (
          <a href={`mailto:${contact}?subject=${encodeURIComponent("Доступ к кабинету RemLab")}`} className={LINK}>{PHONE_STEP_TEXT.noAccessWrite}</a>
        ) : (
          <span>{PHONE_STEP_TEXT.noAccess}</span>
        )}
      </p>
      <Button size="md" color="link-color" href={m.otherHref} className="min-h-11 self-center" data-testid="vhod-other">{m.otherLabel}</Button>
    </form>
  );
}
