import { LinkEnter } from "@/components/lk/LinkEnter";

// Ссылка входа из бота (Z177-n76). Страница ТОКЕН НЕ ЧИТАЕТ и базу не трогает: её открывают Телеграм (предпросмотр) и антивирусы, а гасит ссылку только POST
// (`app/api/lk/login/link/route.ts`). Поэтому и по неверному токену страница одна и та же — «устарела» покажет ответ POST. Адрес не уходит на чужие сайты: referrer `same-origin` (НЕ `no-referrer`: Chrome при нём шлёт форме Origin: null — и вход по ссылке всегда "устарела", кадры на сборке 29.12).
export const metadata = { title: "RemLab · Вход", robots: { index: false, follow: false }, referrer: "same-origin" as const };
export const dynamic = "force-dynamic";

export default async function LinkPage({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  return <LinkEnter token={token} />;
}
