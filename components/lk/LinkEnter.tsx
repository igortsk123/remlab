"use client";

// Страница входа по ссылке из бота (Z177-n76): открыли ссылку — форма сама отправляет токен POST-ом (в адресе ?t=, без собственных полей: тест Z144 запрещает голые поля формы в components/lk) (вход без второго нажатия). Токен гасит только этот POST, не сама страница
// (предпросмотр Телеграма и антивирусы читают страницу без скриптов). Не сработал скрипт — видна кнопка «Войти»; она же работает без JS.

import { useEffect, useRef } from "react";
import { Button } from "@/components/base/buttons/button";
import { BrandMark } from "@/components/lk/BrandMark";

export function LinkEnter({ token }: { token: string }) {
  const form = useRef<HTMLFormElement>(null);
  useEffect(() => {
    form.current?.requestSubmit();
  }, []);
  return (
    <div className="flex min-h-screen flex-col items-center justify-center gap-6 bg-primary px-4 py-10">
      <div className="flex items-center gap-3">
        <BrandMark className="size-7 text-md" />
        <span className="text-lg font-semibold text-primary">RemLab</span>
      </div>
      <form ref={form} method="post" action={`/api/lk/login/link?t=${encodeURIComponent(token)}`} className="flex w-full max-w-[420px] flex-col gap-5 rounded-2xl border border-secondary bg-white p-6 shadow-xs sm:p-8">
        <h1 className="text-xl font-semibold text-primary">Входим…</h1>
        <p className="text-sm text-secondary">Если вход не начался сам — нажмите «Войти».</p>
        <Button type="submit" size="lg" color="primary" className="w-full">
          Войти
        </Button>
      </form>
    </div>
  );
}
