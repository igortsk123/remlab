import { NachisleniyaView } from "@/components/lk/NachisleniyaView";

export const metadata = { title: "Начисления · RemLab ЛК" };

export default async function PartnerAccrualsPage({ params }: { params: Promise<{ id: string }> }) {
  return <NachisleniyaView partnerId={(await params).id} />;
}
