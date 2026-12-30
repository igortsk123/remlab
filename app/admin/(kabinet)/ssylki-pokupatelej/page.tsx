import { SsylkiView } from "@/components/usage/SsylkiView";

export const metadata = { title: "Ссылки покупателей · RemLab ЛК" };

// Z149-s5: сводка, фильтры, таблица по ссылкам покупателей; данные — GET /api/usage/admin (рамка (kabinet) проверяет вход).
export default function SsylkiPokupatelejPage() {
  return <SsylkiView />;
}
