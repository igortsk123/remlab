import { Button } from "@/components/base/buttons/button";
import { BrandMark } from "@/components/lk/BrandMark";

// Ссылка входа не сработала (Z177-n76): ОДНА страница на все причины — нет такой, чужая, просрочена, уже использована, вход закрыт. По ней не видно, какая из них.
export const metadata = { title: "RemLab · Ссылка устарела", robots: { index: false, follow: false } };
export const dynamic = "force-dynamic";

export default function LinkStale() {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center gap-6 bg-primary px-4 py-10">
      <div className="flex items-center gap-3">
        <BrandMark className="size-7 text-md" />
        <span className="text-lg font-semibold text-primary">RemLab</span>
      </div>
      <div className="flex w-full max-w-[420px] flex-col gap-5 rounded-2xl border border-secondary bg-white p-6 shadow-xs sm:p-8">
        <h1 className="text-xl font-semibold text-primary">Ссылка устарела</h1>
        <p className="text-sm text-secondary">Откройте вход и нажмите «Получить код в Телеграме» ещё раз — бот пришлёт новый код и новую ссылку.</p>
        <Button href="/lk/vhod" size="lg" color="primary" className="w-full">
          Открыть вход
        </Button>
      </div>
    </div>
  );
}
