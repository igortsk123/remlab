import { redirect } from "next/navigation";
import { LoginForm } from "@/components/lk/LoginForm";
import { partnerSession } from "@/lib/lk/auth";

export const dynamic = "force-dynamic";

// Куда писать, если ключа нет: адрес задаёт служба (`LK_CONTACT_EMAIL`); нет адреса — ссылка не показывается (выдумывать нельзя).
const contact = (): string | null => {
  const v = (process.env.LK_CONTACT_EMAIL ?? "").trim();
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v) ? v : null;
};

export default async function LkLogin() {
  if (await partnerSession()) redirect("/lk/limit");
  return <LoginForm contact={contact()} />;
}
