import { notFound } from "next/navigation";
import { UploadCard } from "@/components/lk/UploadCard";
import { validJobId } from "@/lib/admin/card";

export const metadata = { title: "Загрузка · RemLab ЛК" };

export default async function UploadCardPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!validJobId(id)) notFound();
  return <UploadCard id={id} />;
}
