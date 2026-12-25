import { requireActivePartner } from "@/lib/lk/auth";
import { LimitView } from "@/components/lk/LimitView";

export const metadata = { title: "Лимит · RemLab ЛК" };

export default async function LimitPage() {
  await requireActivePartner();   // остановленного — на «Задания»: тут действия, ему открыто только чтение готового
  return <LimitView />;
}
