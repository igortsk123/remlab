import { redirect } from "next/navigation";
import { LoginForm } from "@/components/lk/LoginForm";
import { partnerSession } from "@/lib/lk/auth";
import { safeNext } from "@/lib/lk/next";
import { lkTgLink } from "@/lib/lk/tg-bot";

export const dynamic = "force-dynamic";

// Куда писать, если телефона нет в кабинете: адрес задаёт служба (`LK_CONTACT_EMAIL`); нет адреса — ссылка не показывается (выдумывать нельзя).
const contact = (): string | null => {
  const v = (process.env.LK_CONTACT_EMAIL ?? "").trim();
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v) ? v : null;
};

// `?next=` — куда вернуть после входа (`/try`, `/try/<id>/open`, страницы `/lk/…`); чужое и неизвестное отбрасывает `safeNext`.
export default async function LkLogin({ searchParams }: { searchParams: Promise<{ next?: string | string[] }> }) {
  const sp = await searchParams;
  const next = safeNext(Array.isArray(sp.next) ? sp.next[0] : sp.next);
  if (await partnerSession(true)) redirect(next ?? "/lk/limit");
  return <LoginForm contact={contact()} botLink={lkTgLink()} next={next} />;
}
