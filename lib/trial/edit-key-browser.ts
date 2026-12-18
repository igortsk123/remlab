// Ключ правки агента `k` на странице задания `/try/<id>` (клиент): из адреса, а если адрес пришёл без него (переключили язык, скопировали ссылку
// без хвоста) — из браузера, куда агент его уже получал. У покупателя ключа в браузере нет — для него ничего не меняется (T-20261218-agent-put).

const K_RE = /^[A-Za-z0-9_-]{22}$/;
const storeKey = (id: string) => `remlab-trial-k:${id}`;

export function editKeyOf(id: string): string | null {
  if (typeof window === "undefined") return null;
  const fromUrl = new URLSearchParams(window.location.search).get("k");
  try {
    if (fromUrl && K_RE.test(fromUrl)) { localStorage.setItem(storeKey(id), fromUrl); return fromUrl; }
    if (fromUrl) return fromUrl;
    const saved = localStorage.getItem(storeKey(id));
    return saved && K_RE.test(saved) ? saved : null;
  } catch { return fromUrl; }
}
