"use client";

// Вход партнёра по телефону (владелец, TG 5225/5226): телефон → код из Телеграм-бота; второй способ — постоянный код из 6 цифр.
// Та же форма служит входом в «Админ» (`admin`, Z144, TG 5762): другие адреса запросов и два текста; ничего больше не отличается.
// Состояния: «телефон», «код из Телеграма», «подключите бота» (человек ещё не открывал бота), «постоянный код».
// Экран не выдаёт, подключён ли телефон: «неверный телефон или код» — одна фраза. Кнопка всегда активна: пустое поле — подсказка у поля.
// Дизайнер d1, круг 1 (24.12): на шаге кода — «Неверный код»; закрытый вход — не ошибка поля, а плашка со временем и неактивной кнопкой;
// бот открывается кнопкой; номер везде одного вида «+7 900 123-45-67»; вход сам на 6-й цифре.

import { useEffect, useState } from "react";
import { Button } from "@/components/base/buttons/button";
import { BrandMark } from "@/components/lk/BrandMark";
import { Input } from "@/components/base/input/input";
import { LK_BOT_LABEL } from "@/lib/lk/bot-name";
import { formatPhone, normalizePhone } from "@/lib/lk/phone";

const TEXT = {
  emptyPhone: "Введите номер телефона.",
  badPhone: "Проверьте номер: он должен быть вида +7 900 123-45-67.",
  emptyCode: "Введите 6 цифр кода.",
  badCode: "Код — это 6 цифр.",
  wrong: "Неверный телефон или код. Проверьте и попробуйте ещё раз.",
  wrongTg: "Неверный код. Проверьте код из бота или введите постоянный код.",
  server: "Не получилось. Попробуйте ещё раз.",
  blocked: (at: string) => `Слишком много попыток. Вход откроется в ${at}.`,
};
const RESEND_SEC = 60;   // как на сервере: код в бота — не чаще раза в минуту (`TG_RESEND_SEC`)
const LOCK_FALLBACK_SEC = 15 * 60;

type Step = "phone" | "code" | "bot" | "perm";
type Kind = "tg" | "perm";

function Logo({ admin }: { admin: boolean }) {
  return (
    <div className="flex items-center gap-3">
      <BrandMark className="size-7 text-md" />
      <span className="text-lg font-semibold text-primary">{admin ? "RemLab Админ" : "RemLab ЛК"}</span>
    </div>
  );
}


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

const clock = (ms: number) => new Date(ms).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });

export function LoginForm({ contact, botLink, admin = false, next = null }: { contact: string | null; botLink: string | null; admin?: boolean; /** Проверенный путь возврата после входа партнёра (`safeNext`); у «Админ» не используется. */ next?: string | null }) {
  const [step, setStep] = useState<Step>("phone");
  const [phoneText, setPhoneText] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [botOff, setBotOff] = useState(false);
  const [busy, setBusy] = useState(false);
  const [wait, setWait] = useState(0);
  const [until, setUntil] = useState<number | null>(null);
  const [now, setNow] = useState(0);
  const phone = normalizePhone(phoneText);
  const blocked = until !== null && now < until;

  useEffect(() => {
    if (wait <= 0) return;
    const t = setTimeout(() => setWait((w) => w - 1), 1000);
    return () => clearTimeout(t);
  }, [wait]);

  useEffect(() => {
    if (until === null) return;
    setNow(Date.now());
    const t = setInterval(() => {
      const n = Date.now();
      setNow(n);
      if (n >= until) setUntil(null);
    }, 1000);
    return () => clearInterval(t);
  }, [until]);

  const go = (s: Step) => {
    setStep(s);
    setError(null);
    setCode("");
  };

  function phoneProblem(): string | null {
    if (phoneText.trim() === "") return TEXT.emptyPhone;
    return phone ? null : TEXT.badPhone;
  }
  /** Ответ не 200: закрытый вход — плашка со временем (не ошибка поля); иначе текст ошибки. */
  function fail(status: number, j: Record<string, unknown>, kind: Kind | null): void {
    if (status === 429) {
      setUntil(Date.now() + Math.max(1, Number(j.retryAfterSec) || (j.error === "locked" ? LOCK_FALLBACK_SEC : 60)) * 1000);
      return;
    }
    setError(status === 401 ? (kind === "tg" ? TEXT.wrongTg : TEXT.wrong) : TEXT.server);
  }

  /** Запросить код в Телеграм: «ушёл» → шаг кода; «нужен бот» → шаг бота; «бота нет» → постоянный код с пояснением. */
  async function requestCode() {
    if (busy || blocked) return;
    const p = phoneProblem();
    if (p) return setError(p);
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const { status, json } = admin ? await post("/admin/enter", { action: "request", phone: phoneText }) : await post("/api/lk/login", { phone: phoneText });
      if (status === 200) {
        const state = json.state;
        if (state === "sent") {
          setStep("code");
          setCode("");
          setWait(RESEND_SEC);
        } else if (state === "need_bot") setStep("bot");
        else {
          setBotOff(true);
          setStep("perm");
          setNotice("Код из Телеграма пока не подключён — войдите постоянным кодом.");
        }
      } else if (status === 400) setError(TEXT.badPhone);
      else fail(status, json, null);
    } catch {
      setError(TEXT.server);
    }
    setBusy(false);
  }

  async function enter(kind: Kind, value: string = code) {
    if (busy || blocked) return;
    const p = phoneProblem();
    if (p) return setError(p);
    const c = value.trim();
    if (c === "") return setError(TEXT.emptyCode);
    if (!/^\d{6}$/.test(c)) return setError(TEXT.badCode);
    setBusy(true);
    setError(null);
    try {
      const { status, json } = admin
        ? await post("/admin/enter", { action: "verify", phone: phoneText, code: c, kind })
        : await post("/api/lk/login/verify", { phone: phoneText, code: c, kind, ...(next ? { next } : {}) });
      if (status === 200 && typeof json.next === "string") {
        window.location.assign(json.next);
        return;
      }
      fail(status, json, kind);
    } catch {
      setError(TEXT.server);
    }
    setBusy(false);
  }

  const card = "flex w-full max-w-[420px] flex-col gap-5 rounded-2xl border border-secondary bg-white p-6 shadow-xs sm:p-8";
  const shell = (children: React.ReactNode, onSubmit: () => void) => (
    <div className="flex min-h-screen flex-col items-center justify-center gap-6 bg-primary px-4 py-10">
      <Logo admin={admin} />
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
      <p className="mt-3 text-sm leading-6 text-tertiary">{text}</p>
    </div>
  );
  const errorLine = error && (
    <p role="alert" className="-mt-3 text-sm font-medium text-error-primary">
      {error}
    </p>
  );
  const blockedPlate = blocked && until !== null && (
    <p role="alert" className="rounded-lg border border-secondary bg-secondary px-3 py-2 text-sm font-medium text-primary">
      {TEXT.blocked(clock(until))}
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
      onBlur={() => {
        if (phone) setPhoneText(formatPhone(phone));
      }}
      autoFocus
    />
  );
  const codeField = (label: string, kind: Kind) => (
    <Input
      label={label}
      type={kind === "perm" ? "password" : "text"}
      autoComplete={kind === "perm" ? "current-password" : "one-time-code"}
      inputMode="numeric"
      maxLength={6}
      placeholder="6 цифр"
      isInvalid={error !== null}
      value={code}
      onChange={(v) => {
        const d = v.replace(/\D/g, "");
        setCode(d);
        setError(null);
        if (d.length === 6 && phone && !busy && !blocked) void enter(kind, d);
      }}
      autoFocus
    />
  );
  const submit = (label: string) => (
    <Button type="submit" size="lg" color="primary" isLoading={busy} isDisabled={blocked} className="w-full">
      {label}
    </Button>
  );
  const openBot = (label: string) =>
    botLink && (
      <Button href={botLink} target="_blank" rel="noopener noreferrer" size="lg" color="secondary" className="w-full">
        {label}
      </Button>
    );
  const noAccess = (
    <p className="text-center text-sm text-tertiary">
      Нет доступа?{" "}
      {contact ? (
        <a href={`mailto:${contact}?subject=${encodeURIComponent("Доступ к кабинету RemLab")}`} className="font-semibold text-brand-secondary outline-focus-ring hover:underline focus-visible:outline-2">
          Написать нам
        </a>
      ) : (
        <span>Попросите, чтобы вам подключили телефон.</span>
      )}
    </p>
  );

  if (step === "code") {
    return shell(
      <>
        {head("Введите код из Телеграма", <>Мы отправили код в Телеграм (бот {LK_BOT_LABEL}) на номер <span className="font-semibold text-secondary">{phone ? formatPhone(phone) : phoneText}</span>. Он действует 10 минут и сработает один раз. Не пришёл? Откройте бота: код и кнопка входа уже ждут в чате. Если бот попросит номер — нажмите «Поделиться номером». В это же поле подходит и постоянный код.</>)}
        {openBot("Открыть бота в Телеграме")}
        {codeField("Код из Телеграма или постоянный код", "tg")}
        {errorLine}
        {blockedPlate}
        {submit("Войти")}
        <div className="flex flex-col">
          {wait > 0 ? (
            <p role="status" className="flex min-h-11 items-center justify-center text-sm text-secondary">Отправить код ещё раз можно через {wait}&nbsp;с</p>
          ) : (
            <Button size="md" color="link-color" className="min-h-11 self-center" isDisabled={busy || blocked} onPress={() => void requestCode()}>
              Отправить код ещё раз
            </Button>
          )}
          <Button size="md" color="link-color" className="min-h-11 self-center" onPress={() => go("phone")}>Изменить номер</Button>
          <Button size="md" color="link-color" className="min-h-11 self-center" onPress={() => go("perm")}>Войти постоянным кодом</Button>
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
        {openBot("Открыть бота в Телеграме")}
        {errorLine}
        {blockedPlate}
        {submit("Готово — получить код")}
        <div className="flex flex-col">
          <Button size="md" color="link-color" className="min-h-11 self-center" onPress={() => go("phone")}>Изменить номер</Button>
          <Button size="md" color="link-color" className="min-h-11 self-center" onPress={() => go("perm")}>Войти постоянным кодом</Button>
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
        {codeField("Постоянный код", "perm")}
        {errorLine}
        {blockedPlate}
        {submit("Войти")}
        {!botOff && (
          <Button
            size="md"
            color="link-color"
            className="min-h-11 self-center"
            onPress={() => {
              setNotice(null);
              go("phone");
            }}
          >
            Получить код в Телеграме
          </Button>
        )}
        {noAccess}
      </>,
      () => void enter("perm"),
    );
  }

  return shell(
    <>
      {head(admin ? "Вход в «Админ»" : "Вход в кабинет партнёра", admin ? "Введите номер телефона администратора — пришлём код в Телеграм. Ключ и пароль не нужны." : "Введите номер телефона, который вы дали нам при подключении, — пришлём код в Телеграм. Пароль не нужен.")}
      {phoneField}
      {errorLine}
      {blockedPlate}
      {submit("Получить код в Телеграме")}
      <Button size="md" color="link-color" className="min-h-11 self-center" onPress={() => go("perm")}>Войти постоянным кодом</Button>
      {noAccess}
      <Button size="md" color="link-color" href={admin ? "/lk/vhod" : "/admin/vhod"} className="min-h-11 self-center" data-testid="vhod-other">{admin ? "Вход для партнёров" : "Вход для администратора"}</Button>
    </>,
    () => void requestCode(),
  );
}
