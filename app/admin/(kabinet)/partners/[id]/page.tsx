import { Suspense } from "react";
import { PartnerPage } from "@/components/lk/PartnerPage";

export const metadata = { title: "Партнёр · RemLab ЛК" };

// Страница партнёра (Z177-n56): вкладка — в адресе `?tab=`; Suspense нужен компоненту, который читает адрес (useSearchParams).
export default async function PartnerPageRoute({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return (
    <Suspense>
      <PartnerPage partnerId={id} />
    </Suspense>
  );
}
