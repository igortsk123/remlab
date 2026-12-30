import type { Metadata } from "next";
import { ApiDocs } from "@/components/partner-docs/ApiDocs";

// «Инструкция для программиста» без входа (Z119, владелец TG 5188): инструкция партнёра страницей, шапка в духе ЛК — бренд; сквозную шапку
// калькулятора не рисуем (`SiteHeader`, `OWN_HEADER`). Адрес `/partner/api` — тот, что пропускает новый прод (Caddyfile.rem-lab,
// `@partnerdocs`). Текст собран в сборке: от входа и базы страница не зависит. Ссылку «Войти в кабинет» добавить вместе с ЛК (lk-admin).
export const dynamic = "force-static";
export const metadata: Metadata = {
  title: "Инструкция для программиста | RemLab",
  description: "Как подключить сайт к RemLab: ключ, отправка планировки, статусы, сообщения и подпись, лимиты, ошибки, примеры curl.",
  robots: { index: false, follow: false },
};

export default function PublicApiDocsPage() {
  return (
    <div className="min-h-screen bg-secondary text-primary">
      <header className="sticky top-0 z-20 border-b border-secondary bg-primary">
        <div className="mx-auto flex min-h-15 w-full max-w-[1160px] items-center px-4 md:px-10">
          <div className="flex items-center gap-3">
            <span aria-hidden className="size-6 rounded-full bg-brand-solid" />
            <span className="text-lg font-semibold text-primary">RemLab API</span>
          </div>
        </div>
      </header>
      <main className="px-4 py-6 md:px-10 md:py-8">
        <div className="mx-auto w-full max-w-[1080px]">
          <ApiDocs />
        </div>
      </main>
    </div>
  );
}
