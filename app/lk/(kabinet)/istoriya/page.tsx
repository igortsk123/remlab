import { requireActivePartner } from "@/lib/lk/auth";
import { IstoriyaView } from "@/components/lk/IstoriyaView";

export const metadata = { title: "История · RemLab ЛК" };

export default async function IstoriyaPage() {
  await requireActivePartner();   // остановленному — только «Задания» и «Отчёт» (Z134)
  return <IstoriyaView />;
}
