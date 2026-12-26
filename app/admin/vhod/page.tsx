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
  return <LoginForm contact={null} botLink={lkTgLink()} admin />;
}
