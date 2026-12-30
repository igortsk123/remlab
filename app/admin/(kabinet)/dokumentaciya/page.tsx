import { ApiDocs } from "@/components/partner-docs/ApiDocs";

export const metadata = { title: "Инструкция для программиста · RemLab ЛК · Админ" };

// «Админ → Документация API» (Z145-n2, владелец TG 7544–7546): та же инструкция, что у партнёра в кабинете и на открытой странице `/partner/api`,
// но в каркасе «Админ» (меню слева). Вход проверяет `AdminLayout` (`requireAdmin`); `share` — ссылка без входа, которую владелец отдаёт программисту партнёра.
export default function AdminApiDocsPage() {
  return <ApiDocs share />;
}
