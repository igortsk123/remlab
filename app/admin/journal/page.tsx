import { JournalView } from "@/components/lk/JournalView";

export const metadata = { title: "Журнал просмотров · RemLab ЛК" };

export default function JournalPage() {
  return <JournalView cardBase="/admin/uploads/" />;
}
