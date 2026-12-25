import { redirect } from "next/navigation";
import { LoginForm } from "@/components/lk/LoginForm";
import { partnerSession } from "@/lib/lk/auth";
import { lkTgLink } from "@/lib/lk/tg-bot";

export const dynamic = "force-dynamic";

// Куда писать, если телефона нет в кабинете: адрес задаёт служба (`LK_CONTACT_EMAIL`); нет адреса — ссылка не показывается (выдумывать нельзя).
const contact = (): string | null => {
  const v = (process.env.LK_CONTACT_EMAIL ?? "").trim();
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v) ? v : null;
};

export default async function LkLogin() {
  if (await partnerSession(true)) redirect("/lk/limit");
  return <LoginForm contact={contact()} botLink={lkTgLink()} />;
}
