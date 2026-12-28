import { PodpiskaView } from "@/components/lk/PodpiskaView";
import { requireLkPerm } from "@/lib/lk/menu-access";

export const metadata = { title: "Подписка · RemLab ЛК" };

export default async function PodpiskaPage() {
  const p = await requireLkPerm(["finance.view"], { readStopped: true });   // Р2: остановленная компания читает подписку
  return <PodpiskaView readOnly={p.stopped} />;
}
