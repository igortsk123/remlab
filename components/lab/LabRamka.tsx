import type { ReactNode } from "react";
import { LkShell } from "@/components/lk/Shell";
import { LabRamkaFlag } from "@/components/lab/LabKoren";
import { adminRamka } from "@/lib/admin/ramka";
import { labVAdminke } from "@/lib/lab/v-adminke";

// Рамка страниц конвейера (Z177-q24, макет n56ю «/lab внутри Админа»): вошедший админ на тест-сайте (`labVAdminke`) видит страницу в том же каркасе,
// что `/admin/*` — меню слева, пункт подсвечен, на телефоне шапка + полоса только группы «Каталог». Иначе — страница как была (свой <main>, без меню).
// Общая шапка, подвал и плашка cookie сайта прячутся (у кабинета это делает `SiteChrome` по адресу; здесь рамка зависит от входа — прячем меткой).
// Липкие разделы страниц (`MeshCheckNav`, `CutoutCheckNav`) липнут под `--site-header-h`: на ПК шапки нет — 0, на телефоне — высота шапки каркаса
// (строка 44 + 2×8 + 1 и полоса 44 + 2×12 + 1 = 130 px). !important — спрятанная `SiteHeader` всё равно пишет свою высоту (0) в style корня.
export const LAB_RAMKA_CSS = "[data-site-chrome]{display:none}:root{--site-header-h:0px!important}@media (max-width:767px){:root{--site-header-h:130px!important}}"
  // заголовок страницы — как у страниц Админа (`PageHead`: 24 px, с 768 px — 30 px); у двуязычного заголовка вырезок крупнее только русская строка (первый span)
  + "[data-lab-koren] h1,[data-lab-koren] h1>span:first-child{font-size:var(--text-display-xs);line-height:var(--text-display-xs--line-height)}"
  + "@media (min-width:768px){[data-lab-koren] h1,[data-lab-koren] h1>span:first-child{font-size:var(--text-display-sm);line-height:var(--text-display-sm--line-height)}}";
export const LAB_RAMKA_STRIP = "Каталог";

export async function LabRamka({ children }: { children: ReactNode }) {
  if (!(await labVAdminke())) return <>{children}</>;
  return (
    <div data-celi44 className="contents">
      <style>{LAB_RAMKA_CSS}</style>
      <LkShell area="admin" {...adminRamka()} stripSection={LAB_RAMKA_STRIP}>
        <LabRamkaFlag>{children}</LabRamkaFlag>
      </LkShell>
    </div>
  );
}
