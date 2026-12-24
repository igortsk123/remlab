import Link from "next/link";
import { redirect } from "next/navigation";
import { isToken, peekLoginLink } from "@/lib/lk/login-link";

export const dynamic = "force-dynamic";

// Страница по ссылке из письма: сама ничего не гасит — вход только по кнопке (форма POST на `/api/lk/enter`).
// Ссылка уже не годится — сразу на вход с пометкой, не на пустую страницу.
export default async function LkEnter({ searchParams }: { searchParams: Promise<{ t?: string }> }) {
  const { t } = await searchParams;
  if (!isToken(t) || !(await peekLoginLink(t))) redirect("/lk/vhod?e=link");
  return (
    <div className="flex min-h-screen flex-col items-center justify-center gap-6 bg-primary px-4 py-10">
      <div className="flex items-center gap-3">
        <span aria-hidden className="size-7 rounded-full bg-brand-solid" />
        <span className="text-lg font-semibold text-primary">RemLab ЛК</span>
      </div>
      <form method="post" action="/api/lk/enter" className="flex w-full max-w-[420px] flex-col gap-5 rounded-2xl border border-secondary bg-white p-6 shadow-xs sm:p-8">
        <div>
          <div role="heading" aria-level={1} className="text-display-xs font-semibold text-primary">Войти в кабинет</div>
          <p className="mt-1.5 text-sm text-tertiary">Нажмите кнопку — и откроется ваш кабинет. Ссылка сработает один раз.</p>
        </div>
        <input type="hidden" name="t" value={t} />
        <button type="submit" className="min-h-[48px] py-3 w-full rounded-lg bg-brand-solid px-4 text-md font-semibold text-white shadow-xs outline-focus-ring hover:bg-brand-solid_hover focus-visible:outline-2 focus-visible:outline-offset-2">
          Войти
        </button>
        <p className="text-center text-sm text-tertiary">
          Не вы просили ссылку? <Link href="/lk/vhod" className="font-semibold text-brand-secondary hover:underline">Закрыть</Link>
        </p>
      </form>
    </div>
  );
}
