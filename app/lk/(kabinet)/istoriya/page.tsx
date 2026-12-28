import { requireLkPerm } from "@/lib/lk/menu-access";
import { IstoriyaView } from "@/components/lk/IstoriyaView";

export const metadata = { title: "История · RemLab ЛК" };

export default async function IstoriyaPage() {
  await requireLkPerm(["finance.view"], { readStopped: true });   // Р2: остановленная компания читает историю
  return <IstoriyaView />;
}
