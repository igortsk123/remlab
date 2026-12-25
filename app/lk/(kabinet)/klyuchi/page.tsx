import { requireActivePartner } from "@/lib/lk/auth";
import { KeysView } from "@/components/lk/KeysView";

export const metadata = { title: "Ключи и секрет подписи · RemLab ЛК" };

export default async function KeysPage() {
  await requireActivePartner();   // остановленного — на «Задания»: тут действия, ему открыто только чтение готового
  return <KeysView />;
}
