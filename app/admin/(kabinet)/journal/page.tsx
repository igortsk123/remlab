import { JournalView } from "@/components/lk/JournalView";

export const metadata = { title: "Журнал просмотров · RemLab ЛК" };

// ?q=<номер> — открыть журнал сразу с номером загрузки в поиске (ссылка «Весь журнал» из карточки).
export default async function JournalPage({ searchParams }: { searchParams: Promise<{ q?: string | string[] }> }) {
  const raw = (await searchParams).q;
  const q = (Array.isArray(raw) ? raw[0] : raw) ?? "";
  return <JournalView cardBase="/admin/uploads/" initialQ={q.slice(0, 40)} />;
}
