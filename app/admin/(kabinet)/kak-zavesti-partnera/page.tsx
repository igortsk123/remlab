import { ZavestiPartneraView } from "@/components/lk/ZavestiPartneraView";

export const metadata = { title: "Как завести партнёра · RemLab ЛК · Админ" };

// «Админ → Как завести партнёра» (Z145-n2, владелец TG 7544–7546): инструкция владельцу по шагам. Вход проверяет `AdminLayout`.
export default function KakZavestiPartneraPage() {
  return <ZavestiPartneraView />;
}
