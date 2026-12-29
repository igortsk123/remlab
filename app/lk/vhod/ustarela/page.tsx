import { Button } from "@/components/base/buttons/button";
import { BrandMark } from "@/components/lk/BrandMark";

// Ссылка входа не сработала (Z177-n76): ОДНА страница на все причины — нет такой, чужая, просрочена, уже использована, вход закрыт. По ней не видно, какая из них.
// Текст — вердикт d1 (ХОД 20:51). Вторая кнопка — для администратора: та же ссылка могла быть из бота «Админ», а основная кнопка ведёт в кабинет партнёра.
export const metadata = { title: "RemLab · Ссылка использована или устарела", robots: { index: false, follow: false } };
export const dynamic = "force-dynamic";

export default function LinkStale() {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center gap-6 bg-primary px-4 py-10">
      <div className="flex items-center gap-3">
        <BrandMark className="size-7 text-md" />
        <span className="text-lg font-semibold text-primary">RemLab</span>
      </div>
      <div className="flex w-full max-w-[420px] flex-col gap-5 rounded-2xl border border-secondary bg-white p-6 shadow-xs sm:p-8">
        <div>
          <div role="heading" aria-level={1} className="text-display-xs font-semibold text-primary">Эта ссылка уже использована или устарела</div>
          <p className="mt-3 text-sm leading-6 text-tertiary">Если вы уже вошли — кнопка откроет кабинет. Если нет — на странице входа нажмите «Получить код в Телеграме», бот пришлёт новую ссылку.</p>
        </div>
        <div className="flex flex-col gap-3">
          <Button href="/lk/vhod" size="lg" color="primary" className="w-full">
            Открыть вход
          </Button>
          <Button href="/admin/vhod" size="lg" color="secondary" className="w-full">
            Вход для администратора
          </Button>
        </div>
      </div>
    </div>
  );
}
