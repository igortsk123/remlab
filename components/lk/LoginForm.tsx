"use client";

// Вход партнёра (макет, кадр 1): одно поле «Почта», «Получить ссылку». Ссылка приходит на почту, действует 15 минут и срабатывает один раз.
// Ответ сервера всегда один, поэтому и на экране не говорим, есть ли такая почта: «если она подключена — письмо уже в пути».
// Кнопка всегда активна: пустое поле — подсказка у поля. Ошибка — под полем, поле краснеет.

import { useState } from "react";
import { Button } from "@/components/base/buttons/button";
import { Input } from "@/components/base/input/input";

const TEXT = {
  empty: "Введите почту.",
  bad: "Проверьте почту: она должна быть вида name@example.ru.",
  server: "Не получилось отправить. Попробуйте ещё раз.",
  rate: (min: number) => `Слишком много попыток. Подождите ${min} мин. и попробуйте снова.`,
  link: "Ссылка уже не действует: она старая или уже использована. Запросите новую.",
  linkRate: "Слишком много попыток входа. Подождите немного и запросите ссылку снова.",
};
const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;

function Logo() {
  return (
    <div className="flex items-center gap-3">
      <span aria-hidden className="size-7 rounded-full bg-brand-solid" />
      <span className="text-lg font-semibold text-primary">RemLab ЛК</span>
    </div>
  );
}

export function LoginForm({ contact, problem }: { contact: string | null; problem: "link" | "rate" | null }) {
  const [email, setEmail] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState<string | null>(null);

  async function submit() {
    if (busy) return;
    const v = email.trim();
    if (v === "") return setError(TEXT.empty);
    if (!EMAIL.test(v)) return setError(TEXT.bad);
    setBusy(true);
    setError(null);
    try {
      const r = await fetch("/api/lk/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email: v }) });
      const j = (await r.json().catch(() => ({}))) as { retryAfterSec?: number };
      if (r.ok) setSent(v);
      else setError(r.status === 400 ? TEXT.bad : r.status === 429 ? TEXT.rate(Math.max(1, Math.ceil((j.retryAfterSec ?? 60) / 60))) : TEXT.server);
    } catch {
      setError(TEXT.server);
    }
    setBusy(false);
  }

  const card = "flex w-full max-w-[420px] flex-col gap-5 rounded-2xl border border-secondary bg-white p-6 shadow-xs sm:p-8";

  if (sent) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-6 bg-primary px-4 py-10">
        <Logo />
        <div className={card}>
          <div>
            <div role="heading" aria-level={1} className="text-display-xs font-semibold text-primary">Проверьте почту</div>
            <p role="status" className="mt-1.5 text-sm text-tertiary">
              Если <span className="font-semibold text-secondary">{sent}</span> подключена к кабинету, ссылка для входа уже в пути. Она действует 15 минут и сработает один раз.
            </p>
          </div>
          <p className="text-sm text-tertiary">Письма нет несколько минут? Загляните в «Спам» или запросите ссылку ещё раз.</p>
          <Button
            color="secondary"
            size="lg"
            className="w-full"
            onPress={() => {
              setSent(null);
              setError(null);
            }}
          >
            Ввести почту заново
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="flex min-h-screen flex-col items-center justify-center gap-6 bg-primary px-4 py-10">
      <Logo />
      <form
        className={card}
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <div>
          <div role="heading" aria-level={1} className="text-display-xs font-semibold text-primary">Вход в кабинет партнёра</div>
          <p className="mt-1.5 text-sm text-tertiary">Укажите почту, которую вы дали нам при подключении, — пришлём ссылку для входа. Пароль не нужен.</p>
        </div>
        {problem && (
          <p role="alert" className="rounded-lg border border-error_subtle bg-error-primary px-3 py-2 text-sm font-medium text-error-primary">
            {problem === "link" ? TEXT.link : TEXT.linkRate}
          </p>
        )}
        <Input
          label="Почта"
          type="email"
          autoComplete="email"
          placeholder="name@example.ru"
          isInvalid={error !== null}
          value={email}
          onChange={(v) => {
            setEmail(v);
            setError(null);
          }}
          autoFocus
        />
        {error && (
          <p role="alert" className="-mt-3 text-sm font-medium text-error-primary">
            {error}
          </p>
        )}
        <Button type="submit" size="lg" color="primary" isLoading={busy} className="w-full">
          Получить ссылку
        </Button>
        <p className="text-center text-sm text-tertiary">
          Нет доступа?{" "}
          {contact ? (
            <a href={`mailto:${contact}?subject=${encodeURIComponent("Доступ к кабинету RemLab")}`} className="font-semibold text-brand-secondary outline-focus-ring hover:underline focus-visible:outline-2">
              Написать нам
            </a>
          ) : (
            <span className="font-semibold text-secondary">Попросите нас подключить вашу почту</span>
          )}
        </p>
      </form>
    </div>
  );
}
