"use client";

// Вход партнёра (макет, кадры 1, 1б, 1в): одно поле «Ключ доступа» с «глазом», «Войти», «Нет ключа? Написать нам».
// Кнопка всегда активна: пустое поле — подсказка у поля, а не молчаливо серая кнопка. Ошибка — под полем, поле краснеет.

import { useState } from "react";
import { Button } from "@/components/base/buttons/button";
import { Input } from "@/components/base/input/input";

const TEXT = {
  empty: "Вставьте ключ доступа.",
  bad: "Ключ не найден — проверьте, что скопировали его целиком.",
  server: "Не получилось войти. Попробуйте ещё раз.",
  rate: (min: number) => `Слишком много попыток. Подождите ${min} мин. и попробуйте снова.`,
};

export function LoginForm({ contact }: { contact: string | null }) {
  const [key, setKey] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit() {
    if (busy) return;
    if (key.trim() === "") return setError(TEXT.empty);
    setBusy(true);
    setError(null);
    try {
      const r = await fetch("/api/lk/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ key }) });
      const j = (await r.json().catch(() => ({}))) as { error?: string; next?: string; retryAfterSec?: number };
      if (r.ok) {
        window.location.assign(j.next ?? "/lk/limit");
        return;
      }
      setError(r.status === 401 ? TEXT.bad : r.status === 429 ? TEXT.rate(Math.max(1, Math.ceil((j.retryAfterSec ?? 60) / 60))) : TEXT.server);
    } catch {
      setError(TEXT.server);
    }
    setBusy(false);
  }

  return (
    <div className="flex min-h-screen flex-col items-center justify-center gap-6 bg-primary px-4 py-10">
      <div className="flex items-center gap-3">
        <span aria-hidden className="size-7 rounded-full bg-brand-solid" />
        <span className="text-lg font-semibold text-primary">RemLab ЛК</span>
      </div>
      <form
        className="flex w-full max-w-[420px] flex-col gap-5 rounded-2xl border border-secondary bg-white p-6 shadow-xs sm:p-8"
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <div>
          <div role="heading" aria-level={1} className="text-display-xs font-semibold text-primary">Вход в кабинет партнёра</div>
          <p className="mt-1.5 text-sm text-tertiary">Введите ключ доступа, который вам выдали при подключении.</p>
        </div>
        <Input
          label="Ключ доступа"
          type="password"
          autoComplete="off"
          placeholder="rl_live_…"
          hint={error ? undefined : "Ключ — это пароль: никому не передавайте."}
          isInvalid={error !== null}
          value={key}
          onChange={(v) => {
            setKey(v);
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
          Войти
        </Button>
        <p className="text-center text-sm text-tertiary">
          Нет ключа?{" "}
          {contact ? (
            <a href={`mailto:${contact}?subject=${encodeURIComponent("Ключ доступа к кабинету RemLab")}`} className="font-semibold text-brand-secondary outline-focus-ring hover:underline focus-visible:outline-2">
              Написать нам
            </a>
          ) : (
            <span className="font-semibold text-secondary">Попросите его у нас</span>
          )}
        </p>
      </form>
    </div>
  );
}
