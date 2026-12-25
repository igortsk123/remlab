import { BrandMark } from "@/components/lk/BrandMark";

// Вход владельца в «Админ»: одно поле «ключ владельца», отправка POST на `/admin/enter` (ключ в теле запроса, не в адресе).
// Работает без скриптов: обычная форма. Не тот ключ — страница «не найдено» (раздел не выдаёт, что он есть), поэтому подсказок об ошибке нет.
export const metadata = { title: "RemLab ЛК · Вход владельца", robots: { index: false, follow: false } };
export const dynamic = "force-dynamic";

export default function AdminVhod() {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center gap-6 bg-primary px-4 py-10">
      <div className="flex items-center gap-3">
        <BrandMark className="size-7 text-md" />
        <span className="text-lg font-semibold text-primary">RemLab ЛК</span>
      </div>
      <form
        method="post"
        action="/admin/enter"
        autoComplete="off"
        className="flex w-full max-w-[420px] flex-col gap-5 rounded-2xl border border-secondary bg-white p-6 shadow-xs sm:p-8"
      >
        <div className="flex flex-col gap-1">
          <h1 className="text-xl font-semibold text-primary">Вход владельца</h1>
          <p className="text-sm text-tertiary">Введите ключ владельца. Он уходит в запросе, а не в адресе страницы.</p>
        </div>
        <label className="flex flex-col gap-1.5 text-sm font-medium text-secondary">
          Ключ владельца
          <input
            name="o"
            type="password"
            required
            minLength={32}
            maxLength={128}
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            className="min-h-11 w-full rounded-lg border border-primary bg-primary px-3.5 text-md text-primary shadow-xs outline-focus-ring focus-visible:outline-2"
          />
        </label>
        <button
          type="submit"
          className="min-h-11 cursor-pointer rounded-lg bg-brand-solid px-4 text-md font-semibold text-white shadow-xs outline-focus-ring hover:bg-brand-solid_hover focus-visible:outline-2"
        >
          Войти
        </button>
      </form>
    </div>
  );
}
