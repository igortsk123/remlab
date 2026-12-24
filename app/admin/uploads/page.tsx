import { UploadsView } from "@/components/lk/UploadsView";

export const metadata = { title: "Все загрузки · RemLab ЛК" };

export default function UploadsPage() {
  return <UploadsView cardBase="/admin/uploads/" />;
}
