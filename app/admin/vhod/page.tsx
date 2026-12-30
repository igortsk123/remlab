import { redirect } from "next/navigation";
import { LoginForm } from "@/components/lk/LoginForm";
import { isAdminSession } from "@/lib/admin/auth";
import { lkTgLink } from "@/lib/lk/tg-bot";

// Вход в «Админ» по телефону (Z144, TG 5762): та же форма, что у кабинета партнёра (`components/lk/LoginForm.tsx`, `admin`): телефон → код в Телеграм-бот или постоянный код.
// Ключа владельца в форме нет. Вошёл — сразу в «Партнёры». Адреса запросов — `/admin/enter` (`app/admin/enter/route.ts`).
export const metadata = { title: "RemLab Админ · Вход", robots: { index: false, follow: false } };
export const dynamic = "force-dynamic";

export default async function AdminVhod() {
  if (await isAdminSession()) redirect("/admin/partners");
  // data-celi44: цели ≥ 44 px на телефоне (components/base/celi44.ts), как у /lk/vhod (метка там — в app/lk/layout.tsx). Вход лежит вне
  // рамки кабинета (app/admin/(kabinet)/layout.tsx, Z144) — метку ставим здесь: без неё поле «Телефон» было 40 px (Z177-n56т, c5).
  return <div data-celi44 className="contents"><LoginForm contact={null} botLink={lkTgLink()} admin /></div>;
}
