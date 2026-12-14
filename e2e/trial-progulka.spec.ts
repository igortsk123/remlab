import { promises as fs } from "node:fs";
import { expect, test } from "@playwright/test";

// TG 3361: «Развернуться», нажатая сразу после появления, не теряет поворот. Настоящий адаптер pokaz-vid.js в рамке, вместо 3D —
// подставная сцена, которая ведёт себя как боевая: шаг длится 6 с и, пока идёт, сам держит взгляд по пути (любой поворот перетирает).
const SCENA = `<!doctype html><meta charset="utf-8"><body style="margin:0">
<div id="shot" class="on"><canvas id="kadr" style="display:block;width:390px;height:700px"></canvas></div>
<script>
  var cur = 0, items = [], D = {}, VW = {mode: "walk", sel: null}, vzglyad = 0, shag = null, doshel = false;
  function allVariants() { return [{id: "r"}]; }
  function roomIdOf() { return "r"; }
  function skuOf() { return null; }
  var LIVE = {state: "ready", scene: {turn: function (d) { vzglyad += d; }, itemAt: function () { return -1; }}};
</script>
<script>
  // кадры раз в ?kadr мс, таймеры идут как обычно — так выглядит перегруженный телефон
  var ochered = [];
  window.requestAnimationFrame = function (f) { return ochered.push(f); };
  setInterval(function () { ochered.splice(0).forEach(function (f) { f(performance.now()); }); }, +new URLSearchParams(location.search).get("kadr"));
</script>
<script src="/pokaz-vid.js"></script>
<script>
  var el = document.getElementById("kadr");
  var cam = {isPerspectiveCamera: true, aspect: 390 / 700, position: {x: 0, y: 1.6, z: 0}, matrixWorld: {elements: new Array(16).fill(0)}};
  var risovalka = {domElement: el, setClearColor: function () {}, render: function () {}};
  window.__THREE_DEVTOOLS__.dispatchEvent(new CustomEvent("observe", {detail: risovalka}));
  el.addEventListener("pointerup", function () { shag = performance.now(); });
  (function kadrovka() {
    if (shag !== null && !doshel) {
      var dolya = Math.min(1, (performance.now() - shag) / 6000);
      cam.position.x = 5 * dolya;
      vzglyad = 0;                       // на ходу взгляд ведёт сам шаг
      doshel = dolya === 1;
    }
    risovalka.render(null, cam);
    requestAnimationFrame(kadrovka);
  })();
</script>`;

for (const kadr of [16, 1400]) test(`прогулка, кадр раз в ${kadr} мс: «Развернуться», нажатая как только появилась, разворачивает взгляд (TG 3361)`, async ({ page }) => {
  const adapter = await fs.readFile("tools/etazhi-stranica/pokaz-vid.js", "utf8");
  await page.route("http://progulka.test/**", async (route) => {
    const put = new URL(route.request().url()).pathname;
    if (put === "/pokaz-vid.js") return route.fulfill({ contentType: "text/javascript; charset=utf-8", body: adapter });
    const body = put === "/scena" ? SCENA : `<!doctype html><iframe src="/scena?embed=1&kadr=${kadr}" style="width:390px;height:700px;border:0"></iframe>`;
    return route.fulfill({ contentType: "text/html; charset=utf-8", body });
  });
  await page.goto("http://progulka.test/");
  const ramka = page.frameLocator("iframe");
  const scena = page.frames().find((f) => f.url().includes("/scena"))!;
  await scena.waitForFunction("document.querySelector('canvas') && performance.now() > 500");
  await ramka.locator("#kadr").click({ position: { x: 100, y: 500 } });
  await ramka.locator(".pokaz-razv.on button").first().click();
  await scena.waitForFunction("doshel");
  await page.waitForTimeout(2 * kadr);
  expect(await scena.evaluate("vzglyad")).toBe(180);
});
