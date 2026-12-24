import { redirect } from "next/navigation";
import { LoginForm } from "@/components/lk/LoginForm";
import { partnerSession } from "@/lib/lk/auth";

export const dynamic = "force-dynamic";

// Куда писать, если почты нет в кабинете: адрес задаёт служба (`LK_CONTACT_EMAIL`); нет адреса — ссылка не показывается (выдумывать нельзя).
const contact = (): string | null => {
  const v = (process.env.LK_CONTACT_EMAIL ?? "").trim();
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v) ? v : null;
};

export default async function LkLogin({ searchParams }: { searchParams: Promise<{ e?: string }> }) {
  if (await partnerSession()) redirect("/lk/limit");
  const { e } = await searchParams;
  return <LoginForm contact={contact()} problem={e === "link" ? "link" : e === "rate" ? "rate" : null} />;
}
