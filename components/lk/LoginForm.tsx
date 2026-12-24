"use client";

// Вход партнёра по телефону (владелец, TG 5225/5226): телефон → код из Телеграм-бота; второй способ — постоянный код из 6 цифр.
// Состояния: «телефон», «код из Телеграма», «подключите бота» (человек ещё не открывал бота), «постоянный код».
// Экран не выдаёт, подключён ли телефон: «неверный телефон или код» — одна фраза. Кнопка всегда активна: пустое поле — подсказка у поля.

import { useEffect, useState } from "react";
import { Button } from "@/components/base/buttons/button";
import { Input } from "@/components/base/input/input";
import { LK_BOT_LABEL } from "@/lib/lk/bot-name";
import { formatPhone, normalizePhone } from "@/lib/lk/phone";

const TEXT = {
  emptyPhone: "Введите номер телефона.",
  badPhone: "Проверьте номер: он должен быть вида +7 900 123-45-67.",
  emptyCode: "Введите 6 цифр кода.",
  badCode: "Код — это 6 цифр.",
  wrong: "Неверный телефон или код. Проверьте и попробуйте ещё раз.",
  locked: "Слишком много неверных попыток. Вход закрыт на 15 минут.",
  server: "Не получилось. Попробуйте ещё раз.",
  rate: (min: number) => `Слишком много попыток. Подождите ${min} мин. и попробуйте снова.`,
};
const RESEND_SEC = 45;

type Step = "phone" | "code" | "bot" | "perm";

function Logo() {
  return (
    <div className="flex items-center gap-3">
      <span aria-hidden className="size-7 rounded-full bg-brand-solid" />
      <span className="text-lg font-semibold text-primary">RemLab ЛК</span>
    </div>
  );
}

const linkBtn = "min-h-11 cursor-pointer self-center text-sm font-semibold text-brand-secondary outline-focus-ring hover:underline focus-visible:outline-2 disabled:cursor-not-allowed disabled:opacity-50 disabled:no-underline";

async function post(url: string, body: unknown): Promise<{ status: number; json: Record<string, unknown> }> {
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  return { status: r.status, json: (await r.json().catch(() => ({}))) as Record<string, unknown> };
}

function StepNo({ n }: { n: number }) {
  return (
    <span aria-hidden className="flex size-6 shrink-0 items-center justify-center rounded-full bg-brand-primary text-xs font-semibold text-brand-secondary">
      {n}
    </span>
  );
}

export function LoginForm({ contact, botLink }: { contact: string | null; botLink: string | null }) {
  const [step, setStep] = useState<Step>("phone");
  const [phoneText, setPhoneText] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [wait, setWait] = useState(0);
  const phone = normalizePhone(phoneText);

  useEffect(() => {
    if (wait <= 0) return;
    const t = setTimeout(() => setWait((w) => w - 1), 1000);
    return () => clearTimeout(t);
  }, [wait]);

  const go = (s: Step) => {
    setStep(s);
    setError(null);
    setCode("");
  };

  function phoneProblem(): string | null {
    if (phoneText.trim() === "") return TEXT.emptyPhone;
    return phone ? null : TEXT.badPhone;
  }
  function failText(status: number, j: Record<string, unknown>): string {
    if (status === 401) return TEXT.wrong;
    if (status === 429) return j.error === "locked" ? TEXT.locked : TEXT.rate(Math.max(1, Math.ceil((Number(j.retryAfterSec) || 60) / 60)));
    return TEXT.server;
  }

  /** Запросить код в Телеграм: «ушёл» → шаг кода; «нужен бот» → шаг бота; «бота нет» → постоянный код с пояснением. */
  async function requestCode() {
    if (busy) return;
    const p = phoneProblem();
    if (p) return setError(p);
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const { status, json } = await post("/api/lk/login", { phone: phoneText });
      if (status === 200) {
        const state = json.state;
        if (state === "sent") {
          setStep("code");
          setCode("");
          setWait(RESEND_SEC);
        } else if (state === "need_bot") setStep("bot");
        else {
          setStep("perm");
          setNotice("Код из Телеграма пока не подключён — войдите постоянным кодом.");
        }
      } else setError(status === 400 ? TEXT.badPhone : failText(status, json));
    } catch {
      setError(TEXT.server);
    }
    setBusy(false);
  }

  async function enter(kind: "tg" | "perm") {
    if (busy) return;
    const p = phoneProblem();
    if (p) return setError(p);
    if (code.trim() === "") return setError(TEXT.emptyCode);
    if (!/^\d{6}$/.test(code.trim())) return setError(TEXT.badCode);
    setBusy(true);
    setError(null);
    try {
      const { status, json } = await post("/api/lk/login/verify", { phone: phoneText, code: code.trim(), kind });
      if (status === 200 && typeof json.next === "string") {
        window.location.assign(json.next);
        return;
      }
      setError(failText(status, json));
    } catch {
      setError(TEXT.server);
    }
    setBusy(false);
  }

  const card = "flex w-full max-w-[420px] flex-col gap-5 rounded-2xl border border-secondary bg-white p-6 shadow-xs sm:p-8";
  const shell = (children: React.ReactNode, onSubmit: () => void) => (
    <div className="flex min-h-screen flex-col items-center justify-center gap-6 bg-primary px-4 py-10">
      <Logo />
      <form
        className={card}
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          onSubmit();
        }}
      >
        {children}
      </form>
    </div>
  );
  const head = (title: string, text: React.ReactNode) => (
    <div>
      <div role="heading" aria-level={1} className="text-display-xs font-semibold text-primary">{title}</div>
      <p className="mt-1.5 text-sm text-tertiary">{text}</p>
    </div>
  );
  const errorLine = error && (
    <p role="alert" className="-mt-3 text-sm font-medium text-error-primary">
      {error}
    </p>
  );
  const phoneField = (
    <Input
      label="Телефон"
      type="tel"
      autoComplete="tel"
      inputMode="tel"
      placeholder="+7 900 123-45-67"
      isInvalid={error !== null}
      value={phoneText}
      onChange={(v) => {
        setPhoneText(v);
        setError(null);
      }}
      autoFocus
    />
  );
  const codeField = (label: string, secret: boolean) => (
    <Input
      label={label}
      type={secret ? "password" : "text"}
      autoComplete={secret ? "current-password" : "one-time-code"}
      inputMode="numeric"
      maxLength={6}
      placeholder="000000"
      isInvalid={error !== null}
      value={code}
      onChange={(v) => {
        setCode(v.replace(/\D/g, ""));
        setError(null);
      }}
      autoFocus
    />
  );
  const noAccess = (
    <p className="text-center text-sm text-tertiary">
      Нет доступа?{" "}
      {contact ? (
        <a href={`mailto:${contact}?subject=${encodeURIComponent("Доступ к кабинету RemLab")}`} className="font-semibold text-brand-secondary outline-focus-ring hover:underline focus-visible:outline-2">
          Написать нам
        </a>
      ) : (
        <span className="font-semibold text-secondary">Попросите нас подключить ваш телефон</span>
      )}
    </p>
  );

  if (step === "code") {
    return shell(
      <>
        {head("Введите код из Телеграма", <>Мы отправили код в Телеграм (бот {LK_BOT_LABEL}) на номер <span className="font-semibold text-secondary">{phone ? formatPhone(phone) : phoneText}</span>. Он действует 10 минут и сработает один раз.</>)}
        {codeField("Код из 6 цифр", false)}
        {errorLine}
        <Button type="submit" size="lg" color="primary" isLoading={busy} className="w-full">
          Войти
        </Button>
        <div className="flex flex-col">
          <button type="button" className={linkBtn} disabled={wait > 0 || busy} onClick={() => void requestCode()}>
            {wait > 0 ? `Отправить код ещё раз через ${wait} с` : "Отправить код ещё раз"}
          </button>
          <button type="button" className={linkBtn} onClick={() => go("phone")}>Изменить номер</button>
          <button type="button" className={linkBtn} onClick={() => go("perm")}>Войти постоянным кодом</button>
        </div>
      </>,
      () => void enter("tg"),
    );
  }

  if (step === "bot") {
    return shell(
      <>
        {head("Подключите Телеграм-бота", "Один раз — чтобы бот знал, куда присылать коды. Номер в боте должен совпадать с тем, который вы дали нам.")}
        <ol className="flex flex-col gap-3 text-sm text-secondary">
          <li className="flex gap-3"><StepNo n={1} /><span>Откройте в Телеграме бота <b className="font-semibold">{LK_BOT_LABEL}</b>.</span></li>
          <li className="flex gap-3"><StepNo n={2} /><span>Нажмите «Start» (или «Запустить»).</span></li>
          <li className="flex gap-3"><StepNo n={3} /><span>Нажмите «Поделиться номером».</span></li>
        </ol>
        {botLink && (
          <Button href={botLink} target="_blank" rel="noopener noreferrer" size="lg" color="secondary" className="w-full">
            Открыть бота
          </Button>
        )}
        {errorLine}
        <Button type="submit" size="lg" color="primary" isLoading={busy} className="w-full">
          Готово — получить код
        </Button>
        <div className="flex flex-col">
          <button type="button" className={linkBtn} onClick={() => go("phone")}>Изменить номер</button>
          <button type="button" className={linkBtn} onClick={() => go("perm")}>Войти постоянным кодом</button>
        </div>
      </>,
      () => void requestCode(),
    );
  }

  if (step === "perm") {
    return shell(
      <>
        {head("Вход постоянным кодом", "Телефон и постоянный код из 6 цифр, который вам выдали. Бот не нужен.")}
        {notice && <p role="status" className="rounded-lg border border-secondary bg-secondary px-3 py-2 text-sm text-secondary">{notice}</p>}
        {phoneField}
        {codeField("Постоянный код", true)}
        {errorLine}
        <Button type="submit" size="lg" color="primary" isLoading={busy} className="w-full">
          Войти
        </Button>
        <button
          type="button"
          className={linkBtn}
          onClick={() => {
            setNotice(null);
            go("phone");
          }}
        >
          Получить код в Телеграме
        </button>
        {noAccess}
      </>,
      () => void enter("perm"),
    );
  }

  return shell(
    <>
      {head("Вход в кабинет партнёра", "Введите номер телефона, который вы дали нам при подключении, — пришлём код в Телеграм. Пароль не нужен.")}
      {phoneField}
      {errorLine}
      <Button type="submit" size="lg" color="primary" isLoading={busy} className="w-full">
        Получить код в Телеграме
      </Button>
      <button type="button" className={linkBtn} onClick={() => go("perm")}>Войти постоянным кодом</button>
      {noAccess}
    </>,
    () => void requestCode(),
  );
}
