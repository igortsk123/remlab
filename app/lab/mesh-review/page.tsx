import { LabKoren } from "@/components/lab/LabKoren";
import { MeshReviewClient } from "@/components/lab/MeshReviewClient";

export const metadata = {
  title: "Проверка 3D-мешей",
  robots: { index: false, follow: false },
};

// Единая страница человеческой проверки ориентаций (ADR-0131). Доступ — по коду
// (кука HttpOnly), задачи и решения ходят через /api/lab/mesh-review/*.
// Z3184 (план Астры №123): внутри рамки «Админ» (её ставит раскладка рядом) корень — блок div без полей и ширины, их даёт каркас; вне рамки — прежний
// элемент main с прежними классами. Свой main под main каркаса дал бы две главные области на странице.
export default function MeshReviewPage() {
  return (
    <LabKoren className="mx-auto max-w-5xl px-4">
      <MeshReviewClient />
    </LabKoren>
  );
}
