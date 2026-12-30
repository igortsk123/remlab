"use client";

// Каркас ЛК и «Админ» (макет T-20261223-lk-dizajn, кадры 7 и 8): на ПК — боковое меню шириной 280 (логотип, пункты, раздел, карточка
// аккаунта, «Выйти»); на телефоне — шапка (меню, бренд, «Выйти») и ряд чипов-разделов, меню выезжает слева.
// Пункты приходят снаружи (`menu.ts`): страница сама решает, какие разделы показать этому человеку.

import { useEffect, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Menu02 } from "@untitledui/icons";
import { Button } from "@/components/base/buttons/button";
import { CloseButton } from "@/components/base/buttons/close-button";
import { cx } from "@/utils/cx";
import { BrandMark } from "@/components/lk/BrandMark";
import type { Perm } from "@/lib/access/roles";
import { adminSectionsFor, isActive, lkItemsFor, type MenuSection } from "@/components/lk/menu";

export type ShellAccount = { name: string; hint: string; /** Права вошедшего (`permsOf`): меню ЛК строится по ним; не переданы — пунктов ЛК нет (закрыто по умолчанию). */ perms?: Perm[] };

// Из серверного макета в каркас идут только строки: иконки — функции, через границу сервер/браузер они не проходят (тест `lk-admin-partners`).
// Пункты ЛК партнёра (`LK_ITEMS`) — для области "lk": партнёр видит только свои разделы, раздела «Админ» у него нет.
type Props = { area: "admin" | "lk"; account: ShellAccount; exitAction: string; children: ReactNode; /** Компания остановлена: в меню только пункты `readOnlyOk` («Задания», «Отчёт»). */ readOnly?: boolean;
  /** Пункт «Проверка подключения» (только тест-сайт): сервер передаёт `lkApiProverkaOn()` (`lib/lk/api-proverka-on.ts`); по умолчанию — нет. */ apiProverka?: boolean;
  /** Страницы /lab/* открыты вошедшему администратору без ключа проверяющего (только тест-сайт): сервер передаёт `labOpenForAdmin()` (`lib/lab/otkryt-adminu.ts`); по умолчанию — нет, подсказка про ключ остаётся. */ labOpen?: boolean;
  /** Полоса телефона — только эта группа меню, с подписью «Название:» (страницы `/lab/*` внутри Админа, Z177-q24, макет n56ю); не задано — все свои пункты, как было. */ stripSection?: string };

const sectionsOf = (area: Props["area"], perms: Perm[] | undefined, readOnly: boolean, apiProverka: boolean, labOpen: boolean): MenuSection[] =>
  area === "admin" ? adminSectionsFor({ apiProverka, labOpen }) : [{ items: lkItemsFor(perms ?? [], readOnly, { apiProverka }) }];

function Brand({ area }: { area: Props["area"] }) {
  return (
    <div className="flex items-center gap-3">
      <BrandMark />
      <span className="text-lg font-semibold text-primary">{area === "admin" ? "RemLab Админ" : "RemLab ЛК"}</span>
    </div>
  );
}

function ExitForm({ action, className }: { action: string; className?: string }) {
  return (
    <form method="post" action={action}>
      <Button type="submit" size="md" color="link-gray" className={cx("min-h-11", className)}>
        Выйти
      </Button>
    </form>
  );
}

function Menu({ sections, pathname, onNavigate }: { sections: MenuSection[]; pathname: string; onNavigate?: () => void }) {
  return (
    <nav aria-label="Разделы кабинета" className="flex flex-col gap-1">
      {sections.map((s, i) => (
        <div key={s.title ?? i} className={cx("flex flex-col gap-1", i > 0 && "mt-4")}>
          {s.title && <div className="px-3 pb-1 pt-2 text-xs font-semibold text-quaternary">{s.title}</div>}
          {s.items.map((it) => {
            if (it.external) {
              // Страница со своим входом (`/lab/*`): новая вкладка, подпись — чем откроется
              return (
                <a
                  key={it.href}
                  href={it.href}
                  target="_blank"
                  rel="noopener noreferrer"
                  onClick={onNavigate}
                  className="flex min-h-11 items-center gap-3 rounded-lg px-3 py-1.5 text-sm font-semibold text-secondary hover:bg-secondary_hover md:min-h-9"
                >
                  <it.icon aria-hidden className="size-5 shrink-0 text-fg-quaternary" />
                  <span className="flex flex-col">
                    <span>{it.label}</span>
                    {it.hint && <span className="text-xs font-normal text-tertiary">{it.hint}</span>}
                  </span>
                </a>
              );
            }
            const on = isActive(pathname, it.href);
            return (
              <Link
                key={it.href}
                href={it.href}
                onClick={onNavigate}
                aria-current={on ? "page" : undefined}
                className={cx(
                  "flex min-h-11 items-center gap-3 rounded-lg px-3 py-1.5 text-sm font-semibold md:min-h-9",
                  on ? "bg-brand-primary text-brand-secondary" : "text-secondary hover:bg-secondary_hover",
                )}
              >
                <it.icon aria-hidden className={cx("size-5 shrink-0", on ? "text-fg-brand-secondary" : "text-fg-quaternary")} />
                {/* длинное название переносится на вторую строку по словам, значок не сжимается (d1: «Инструкция для программиста» на 1280) */}
                <span className="min-w-0">{it.label}</span>
              </Link>
            );
          })}
        </div>
      ))}
    </nav>
  );
}

function Account({ account, exitAction }: { account: ShellAccount; exitAction: string }) {
  return (
    <div className="mt-auto flex flex-col gap-3">
      <div className="flex items-center gap-3 rounded-xl border border-secondary p-3">
        <span aria-hidden className="flex size-10 shrink-0 items-center justify-center rounded-full bg-brand-primary text-sm font-semibold text-brand-secondary">
          {account.name.slice(0, 1)}
        </span>
        <div className="min-w-0">
          <div className="truncate text-sm font-semibold text-primary">{account.name}</div>
          <div className="truncate text-xs text-tertiary">{account.hint}</div>
        </div>
      </div>
      <ExitForm action={exitAction} className="px-3 text-left" />
    </div>
  );
}

export function LkShell({ area, account, exitAction, children, readOnly = false, apiProverka = false, labOpen = false, stripSection }: Props) {
  const sections = sectionsOf(area, account.perms, readOnly, apiProverka, labOpen);
  const pathname = usePathname();
  // Телефон: полоса разделов листается вбок — текущий раздел ставим в середину видимой части (иначе он за краем и не видно, что полоса листается)
  const strip = useRef<HTMLElement>(null);
  useEffect(() => {
    const nav = strip.current;
    const on = nav?.querySelector<HTMLElement>('[aria-current="page"]');
    if (nav && on) nav.scrollLeft = Math.max(0, on.offsetLeft - (nav.clientWidth - on.offsetWidth) / 2);
  }, [pathname]);
  const [open, setOpen] = useState(false);
  // Ряд чипов на телефоне — только свои страницы кабинета; внешние и `/lab/*` — в выезжающем меню (на `/admin/*` полоса прежняя).
  // На страницах `/lab/*` внутри Админа — только их группа («Каталог: Магазины · Приёмка мешей · …»), чтобы рядом были соседние страницы.
  const stripSec = stripSection ? sections.find((s) => s.title === stripSection) : undefined;
  const flat = stripSec ? stripSec.items.filter((it) => !it.external) : sections.flatMap((s) => s.items).filter((it) => !it.external && !it.lab);
  return (
    <div className="min-h-screen bg-secondary text-primary md:flex">
      {/* ПК: боковое меню */}
      {/* Колонка тянется на всю высоту страницы (фон не обрывается), само меню внутри — липкое на высоту окна */}
      <aside className="hidden w-70 shrink-0 border-r border-secondary bg-primary md:block">
        <div className="sticky top-0 flex h-screen flex-col gap-6 px-4 py-6">
          <div className="px-3">
            <Brand area={area} />
          </div>
          <Menu sections={sections} pathname={pathname} />
          <Account account={account} exitAction={exitAction} />
        </div>
      </aside>

      {/* Телефон: шапка и ряд разделов — ОДНИМ закреплённым блоком (меню видно при любой прокрутке, правило «Админ»: меню всегда закреплено) */}
      <header className="sticky top-0 z-20 md:hidden">
        <div className="flex items-center justify-between border-b border-secondary bg-primary px-4 py-2">
          <div className="flex items-center gap-2">
            <Button size="md" color="tertiary" iconLeading={Menu02} aria-label="Открыть меню" className="size-11" onPress={() => setOpen(true)} />
            <Brand area={area} />
          </div>
          <ExitForm action={exitAction} className="text-fg-brand-secondary" />
        </div>
        <nav ref={strip} aria-label="Разделы" className="flex gap-2 overflow-x-auto border-b border-secondary bg-primary px-4 py-3">
          {stripSec && <span className="flex shrink-0 items-center text-sm font-semibold text-tertiary">{stripSec.title}:</span>}
          {flat.map((it) => {
            const on = isActive(pathname, it.href);
            return (
              <Link
                key={it.href}
                href={it.href}
                aria-current={on ? "page" : undefined}
                className={cx(
                  "flex min-h-11 shrink-0 items-center rounded-full px-4 text-sm font-semibold ring-1 ring-inset",
                  on ? "bg-brand-solid text-white ring-transparent" : "bg-primary text-secondary ring-primary",
                )}
              >
                {it.label}
              </Link>
            );
          })}
        </nav>
      </header>

      {open && (
        <div className="fixed inset-0 z-30 md:hidden">
          <div aria-hidden="true" onClick={() => setOpen(false)} className="absolute inset-0 cursor-pointer bg-black/40" />
          <div className="absolute inset-y-0 left-0 flex w-75 flex-col gap-6 bg-primary px-4 py-6 shadow-xl">
            <div className="flex items-center justify-between">
              <Brand area={area} />
              <CloseButton size="md" label="Закрыть меню" slot={null} onPress={() => setOpen(false)} />
            </div>
            <Menu sections={sections} pathname={pathname} onNavigate={() => setOpen(false)} />
            <Account account={account} exitAction={exitAction} />
          </div>
        </div>
      )}

      <main className="min-w-0 flex-1 px-4 py-6 md:px-10 md:py-8">
        <div className="mx-auto w-full max-w-[1080px]">{children}</div>
      </main>
    </div>
  );
}
