# pdf.js 4.10.38 — откуда он и когда обновлять

Файлы `pdf.min.mjs` и `pdf.worker.min.mjs` — БЕЗ ИЗМЕНЕНИЙ из npm-пакета `pdfjs-dist@4.10.38` (`build/`), лицензия Apache-2.0 (`LICENSE`).

Нужны странице тура `/try`: слева «Исходный лист» из PDF — первая страница целиком (`tools/scout/flat215-demo/index.html:trPdfPage1`,
адрес `TR_PDFJS`). Браузер грузит их только когда у агента PDF. Внешним адресом не пользуемся (решение директора 17.12).

Версия в имени папки: закреплённые копии тура ссылаются на неё и не ломаются при обновлении. Новая версия — новая папка и новый `TR_PDFJS`.

    curl -o public/vendor/pdfjs-<версия>/pdf.min.mjs https://cdn.jsdelivr.net/npm/pdfjs-dist@<версия>/build/pdf.min.mjs
