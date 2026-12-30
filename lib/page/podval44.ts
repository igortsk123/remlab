// Ссылки сквозного подвала (`app/layout.tsx`) на партнёрских страницах `/partner/*` стоят отдельно → на телефоне (≤640 px,
// как Tailwind max-sm) цель ≥44 px (Z177-n56о, вариант B). Подключает только `app/partner/layout.tsx`: публичные страницы
// сайта (/try, /demo, лендинги) и их подвал не меняются ни на пиксель; на ПК вид прежний. Меняется только высота зоны нажатия.
export const PODVAL44_CSS = "@media not all and (min-width:40rem){body footer.container a{display:inline-flex;align-items:center;min-height:44px}}";
