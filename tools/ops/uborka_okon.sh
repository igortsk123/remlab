#!/usr/bin/env bash
# Z3946 · уборка старых папок окон (cpu1) и копий кода (pakardev ~/remlab-wt). ПО УМОЛЧАНИЮ СУХО — только список; --primenit — снимать.
#   uborka_okon.sh --vid cpu1 --koren /home/remlab [--chasy 24] [--primenit] [--arhiv DIR] [--zhurnal FILE]
#   uborka_okon.sh --vid wt   --koren ~/remlab-wt  [--chasy 48] [--primenit] [--zhurnal FILE]
# Запуск по расписанию и на cpu1 — через tools/ops/uborka_okon.py (там же замок и выбор машины).
# Кандидат — папка прямо в корне (не ссылка, не точка монтирования):
#   cpu1: имя окна «<буква><1–2 цифры>[-…]» (r7, a4-z183b, d1-prk-wt), tp, tmp-*, клоны a8-*;   wt: любая копия git (файл .git) в ~/remlab-wt.
# Снимается, только если всё сразу:
#   • ни один процесс не держит: cwd внутри или путь папки в командной строке (postgres -D, next, pytest);
#   • нет файлов и папок новее --chasy ч (node_modules/.next/.venv не смотрим);
#   • копия git (файл .git): `git status` чист и HEAD лежит хоть в одной ветке (иначе коммиты потеряются) → `git worktree remove` БЕЗ --force;
#   • клон git (папка .git): чист, нет коммитов вне remotes и нет stash — или рядом bundle <корень>/arhiv-a8/<имя>.bundle → rm;
#   • не-git (только cpu1): внутри нет вложенного .git; сперва мелкий код (*.py *.sh *.mjs *.ts *.tsx *.js *.json *.md ≤1 МБ) — в tgz в --arhiv, потом rm;
#     tgz не записался — папка не трогается; есть 3D-файлы (glb gltf obj ply fbx blend stl usdz) — не трогается (в tgz идёт только код).
# НЕ ТРОГАЕТ НИКОГДА (cpu1): 3D-данные (z116n8, z167*, a5w*, c4-n59, a3-p67*, n41, a3-n44), jobs*, repo, venv*, remlab-*, arhiv*, snyato*, mnt, na-azure*, скрытые; rm — только
#   --one-file-system и только прямой потомок корня. Журнал снятого — --zhurnal (по умолчанию <корень>/uborka-okon.log); итог одной строкой в stdout.
set -u
vid='' koren='' chasy='' rezhim=suho arhiv='' zhurnal=''
while [ $# -gt 0 ]; do
  case "$1" in
    --vid) vid=${2:-}; shift 2 ;;
    --koren) koren=${2:-}; shift 2 ;;
    --chasy) chasy=${2:-}; shift 2 ;;
    --primenit) rezhim=primenit; shift ;;
    --suho) rezhim=suho; shift ;;
    --arhiv) arhiv=${2:-}; shift 2 ;;
    --zhurnal) zhurnal=${2:-}; shift 2 ;;
    *) echo "uborka_okon: неизвестный ключ $1" >&2; exit 2 ;;
  esac
done
case "$vid" in cpu1) : "${chasy:=24}" ;; wt) : "${chasy:=48}" ;; *) echo "uborka_okon: --vid cpu1|wt" >&2; exit 2 ;; esac
case "$chasy" in ''|*[!0-9]*) echo "uborka_okon: --chasy — целое число часов" >&2; exit 2 ;; esac
[ "$chasy" -ge 12 ] || { echo "uborka_okon: --chasy меньше 12 не бывает (живые прогоны)" >&2; exit 2; }
[ -n "$koren" ] && [ -d "$koren" ] || { echo "uborka_okon: нет корня «$koren»" >&2; exit 2; }
koren=$(cd "$koren" && pwd -P)
[ "$koren" = / ] && { echo "uborka_okon: корень / — отказ" >&2; exit 2; }
: "${arhiv:=$koren/arhiv-uborka}" "${zhurnal:=$koren/uborka-okon.log}"
tishe=''
command -v ionice >/dev/null 2>&1 && tishe='ionice -c3'
command -v nice >/dev/null 2>&1 && tishe="$tishe nice -n19"

if [ "$vid" = cpu1 ]; then
  ZASHCHITA='^(z116n8|z167.*|a5w.*|c4-n59|a3-p67.*|n41|a3-n44|a2|a6-stend.*|d1-3f-run|d1-n91z|a6-demo|a16-priemka|z209|pr-zashchita.*|jobs.*|repo|venv.*|remlab-.*|arhiv.*|snyato.*|mnt|na-azure.*|\..*)$'
  IMYA='^([a-z][0-9]{1,2}(-.+)?|tp|tmp-.+|a8-.+)$'
else                                                            # в ~/remlab-wt копии зовут и remlab-p21-z…: защита — только скрытые
  ZASHCHITA='^\..*$'
  IMYA='.'
fi

# кто что держит: cwd и командные строки всех процессов — строка на процесс, в конце пробел (для «путь целиком»)
derzhat=$(for p in /proc/[0-9]*; do
  c=$(readlink "$p/cwd" 2>/dev/null) && printf '%s/ \n' "$c"
  [ -r "$p/cmdline" ] && { tr '\0' ' ' < "$p/cmdline" 2>/dev/null; echo ' '; }
done)
zanyato() { printf '%s\n' "$derzhat" | grep -qF -e "$1/" -e "$1 "; }
svezhee() {
  [ -n "$(find "$1" -xdev \( -name node_modules -o -name .next -o -name .venv \) -prune -o -mmin "-$((chasy * 60))" -print -quit 2>/dev/null)" ]
}
log() { printf '%s uborka-okon %s %s\n' "$(date -u +%FT%H:%MZ)" "$vid" "$*" >> "$zhurnal"; }
kandidaty=0 mb_vsego=0 snyato=0 mb_snyato=0 propushcheno=0
propusk() { propushcheno=$((propushcheno + 1)); echo "ПРОПУСК $1: $2"; }

snyat() {   # $1 имя, $2 путь, $3 вид (worktree|klon|papka), $4 МБ
  local n=$1 d=$2 k=$3 s=$4 t
  if [ "$rezhim" != primenit ]; then echo "проба: $n ${s}МБ ($k)"; return 0; fi
  case "$k" in
    worktree)
      $tishe git -C "$d" worktree remove "$d" >/dev/null 2>&1 && [ ! -e "$d" ] || { propusk "$n" 'git worktree remove отказал'; return 1; } ;;
    klon)
      $tishe rm -rf --one-file-system -- "$d" || { propusk "$n" 'rm не прошёл'; return 1; } ;;
    papka)
      mkdir -p "$arhiv" || { propusk "$n" "архив $arhiv не создан"; return 1; }
      t="$arhiv/$n-$(date -u +%Y%m%d%H%M)-kod.tgz"
      (cd "$koren" && find "$n" -xdev \( -name node_modules -o -name .next -o -name .venv -o -name 'venv*' \) -prune -o -type f -size -1024k \
        \( -name '*.py' -o -name '*.sh' -o -name '*.mjs' -o -name '*.ts' -o -name '*.tsx' -o -name '*.js' -o -name '*.json' -o -name '*.md' \) -print0 \
        | tar --null -czf "$t" -T -) && [ -s "$t" ] || { propusk "$n" "код не записан в $t — папку не трогаю"; return 1; }
      $tishe rm -rf --one-file-system -- "$d" || { propusk "$n" 'rm не прошёл'; return 1; } ;;
  esac
  snyato=$((snyato + 1)); mb_snyato=$((mb_snyato + s))
  log "снято $d ${s}МБ ($k${t:+, код → $t})"
}

for d in "$koren"/*/; do
  [ -d "$d" ] || continue
  d=${d%/}; n=${d##*/}
  case "$n" in ''|.|..|*/*) continue ;; esac
  printf '%s\n' "$n" | grep -qE "$ZASHCHITA" && continue
  printf '%s\n' "$n" | grep -qE "$IMYA" || continue
  [ -L "$d" ] && continue
  mountpoint -q "$d" 2>/dev/null && { propusk "$n" 'точка монтирования'; continue; }
  if [ -f "$d/.git" ]; then k=worktree
  elif [ -d "$d/.git" ]; then k=klon
  else k=papka; fi
  [ "$vid" = wt ] && [ "$k" != worktree ] && continue         # в ~/remlab-wt — только копии git
  zanyato "$d" && { propusk "$n" 'процесс внутри'; continue; }
  svezhee "$d" && { propusk "$n" "файл новее $chasy ч"; continue; }
  case "$k" in
    worktree)
      git -C "$d" rev-parse --git-dir >/dev/null 2>&1 || { propusk "$n" 'копия git сломана'; continue; }
      [ -z "$(git -C "$d" status --porcelain 2>/dev/null | head -1)" ] || { propusk "$n" 'изменения в копии'; continue; }
      [ -n "$(git -C "$d" for-each-ref --contains HEAD --count=1 --format=x refs/heads refs/remotes 2>/dev/null)" ] \
        || { propusk "$n" 'HEAD ни в одной ветке — коммиты потеряются'; continue; } ;;
    klon)
      b="$koren/arhiv-a8/$n.bundle"
      if [ ! -s "$b" ]; then
        [ -z "$(git -C "$d" status --porcelain 2>/dev/null | head -1)" ] || { propusk "$n" 'изменения в клоне, bundle нет'; continue; }
        [ -z "$(git -C "$d" log --branches --tags --not --remotes --oneline -1 2>/dev/null)" ] || { propusk "$n" 'коммиты вне remotes, bundle нет'; continue; }
        [ -z "$(git -C "$d" stash list 2>/dev/null | head -1)" ] || { propusk "$n" 'stash, bundle нет'; continue; }
      fi ;;
    papka)
      [ -z "$(find "$d" -xdev -mindepth 1 -name .git -print -quit 2>/dev/null)" ] || { propusk "$n" 'внутри git — вручную'; continue; }
      [ -z "$(find "$d" -xdev -type f \( -iname '*.glb' -o -iname '*.gltf' -o -iname '*.obj' -o -iname '*.ply' -o -iname '*.fbx' -o -iname '*.blend' \
        -o -iname '*.stl' -o -iname '*.usdz' \) -print -quit 2>/dev/null)" ] || { propusk "$n" '3D-данные (glb/obj/ply…) — вручную'; continue; } ;;
  esac
  s=$(du -smx "$d" 2>/dev/null | cut -f1); s=${s:-0}
  kandidaty=$((kandidaty + 1)); mb_vsego=$((mb_vsego + s))
  snyat "$n" "$d" "$k" "$s"
done
itog="$rezhim $vid $koren: старше $chasy ч — $kandidaty (${mb_vsego} МБ), снято $snyato (${mb_snyato} МБ), пропущено $propushcheno"
echo "$itog"
[ "$rezhim" = primenit ] && log "итог: $itog"
df -h "$koren" 2>/dev/null | tail -1
exit 0
