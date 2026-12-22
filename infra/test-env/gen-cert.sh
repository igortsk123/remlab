#!/usr/bin/env bash
# Z101 · план А6/А11: сертификат стенда `remlab-test`. Свой удостоверяющий центр (УЦ) стенда на 2 года — владелец доверяет ему ОДИН раз —
# и сертификат сайта на 30 дней, подписанный этим УЦ; SAN = ОБА адреса (основной ZeroTier и запасной LAN). Перевыпуск по сроку браузер
# владельца больше не ругает (УЦ тот же). Ключи создаются здесь и остаются на диске стенда (/mnt/test-sreda/stend/certs, права 600);
# в репозиторий и в журналы не попадают.
#   gen-cert.sh <каталог> [IP ...]            выпустить сейчас (УЦ создаётся, если его нет); по умолчанию 192.168.0.44 и 10.129.102.85
#   gen-cert.sh --proba <каталог> [IP ...]    пробный выпуск в <каталог>/proba/ со сверкой SAN, цепочки и пары ключ↔сертификат; рабочий НЕ меняется
#   gen-cert.sh --obnovit <каталог> [IP ...]  до конца срока < CERT_RENEW_DAYS (20) или сертификата нет → проба → замена (mv); иначе ничего
#   gen-cert.sh --srok <каталог>              сколько дней осталось: сайт и УЦ
# Коды: 0 — ок (--obnovit печатает «обновлён» или «не нужно»), 1 — сбой выпуска или сверки (рабочий сертификат не тронут), 2 — плохой аргумент,
#       4 — УЦ кончается (< CA_WARN_DAYS, 60 дн.): новый УЦ — только руками, владелец ставит доверие заново; сам УЦ не перевыпускаю.
# cert.pem = сертификат сайта + УЦ (цепочка целиком: сторож срока снаружи видит и срок УЦ); ca.pem рядом — его владелец ставит в доверенные.
set -euo pipefail

mode=vypusk
case "${1:-}" in --proba) mode=proba; shift;; --obnovit) mode=obnovit; shift;; --srok) mode=srok; shift;; esac
out="${1:?каталог для cert.pem/key.pem}"; shift || true
ips=("$@")
[ ${#ips[@]} -gt 0 ] || ips=(192.168.0.44 10.129.102.85)
days="${CERT_DAYS:-30}"
ca_days="${CA_DAYS:-730}"
renew="${CERT_RENEW_DAYS:-20}"
ca_warn="${CA_WARN_DAYS:-60}"

san=""
for ip in "${ips[@]}"; do
  [[ "$ip" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]] || { echo "не IPv4: $ip" >&2; exit 2; }
  san="${san:+$san,}IP:$ip"
done

umask 077
ca_pem="$out/ca.pem"; ca_key="$out/ca/ca.key"; proba="$out/proba"

dni_do() {  # целых дней до конца первого сертификата в файле (отрицательное — уже истёк)
  local end; end=$(openssl x509 -in "$1" -noout -enddate 2>/dev/null | cut -d= -f2) || true
  [ -n "$end" ] || { echo -99999; return 0; }   # не сертификат (испорчен) — считается истёкшим: --obnovit перевыпустит
  echo $(( ($(date -d "$end" +%s) - $(date +%s)) / 86400 ))
}

ensure_ca() {
  if [ -s "$ca_pem" ] || [ -s "$ca_key" ]; then
    [ -s "$ca_pem" ] && [ -s "$ca_key" ] || { echo "УЦ неполный: нужны оба $ca_pem и $ca_key" >&2; exit 1; }
    return 0
  fi
  [ "$mode" = vypusk ] || { echo "нет УЦ стенда — сперва: gen-cert.sh $out" >&2; exit 1; }
  mkdir -p "$out/ca"; chmod 700 "$out/ca"
  openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -sha256 -days "$ca_days" \
    -subj "/O=remlab-test/CN=remlab-test CA" \
    -addext "basicConstraints=critical,CA:TRUE,pathlen:0" -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -keyout "$ca_key" -out "$ca_pem" 2>/dev/null
  chmod 600 "$ca_key"; chmod 644 "$ca_pem"
  echo "создан УЦ стенда: $ca_pem (${ca_days} дн.) — владелец ставит его в доверенные ОДИН раз; отпечаток: $(openssl x509 -in "$ca_pem" -noout -fingerprint -sha256 | cut -d= -f2)"
}

vypusk_v_probu() {  # новый ключ и сертификат сайта — в $proba; рабочие файлы не трогаются
  mkdir -p "$proba"
  openssl req -new -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -sha256 \
    -subj "/O=remlab-test/CN=${ips[0]}" -keyout "$proba/key.pem" -out "$proba/req.csr" 2>/dev/null
  openssl x509 -req -sha256 -days "$days" -in "$proba/req.csr" -CA "$ca_pem" -CAkey "$ca_key" \
    -set_serial "0x$(openssl rand -hex 16)" \
    -extfile <(printf 'subjectAltName=%s\nbasicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=serverAuth\n' "$san") \
    -out "$proba/leaf.pem" 2>/dev/null
  cat "$proba/leaf.pem" "$ca_pem" > "$proba/cert.pem"
  chmod 600 "$proba/key.pem"; chmod 644 "$proba/cert.pem" "$proba/leaf.pem"
}

sverka() {  # $1 — каталог с cert.pem/key.pem/leaf.pem; без неё сертификат молча подошёл бы только одному адресу или не тому ключу
  local d="$1" got
  got=$(openssl x509 -in "$d/cert.pem" -noout -ext subjectAltName)
  for ip in "${ips[@]}"; do
    grep -q "IP Address:$ip" <<<"$got" || { echo "в SAN нет $ip" >&2; return 1; }
  done
  openssl verify -CAfile "$ca_pem" "$d/leaf.pem" >/dev/null 2>&1 || { echo "сертификат сайта не проверяется УЦ стенда" >&2; return 1; }
  [ "$(openssl x509 -in "$d/cert.pem" -noout -pubkey)" = "$(openssl pkey -in "$d/key.pem" -pubout 2>/dev/null)" ] \
    || { echo "ключ не от этого сертификата" >&2; return 1; }
  [ "$(dni_do "$d/cert.pem")" -ge $((days - 1)) ] || { echo "срок нового сертификата короче ${days} дн." >&2; return 1; }
}

zamena() {  # проверенная проба → рабочие файлы (mv в пределах диска стенда: файл заменяется целиком)
  mv -f "$proba/key.pem" "$out/key.pem"
  mv -f "$proba/cert.pem" "$out/cert.pem"
}

proverit_uc() {
  local d; d=$(dni_do "$ca_pem")
  if [ "$d" -lt "$ca_warn" ]; then
    echo "❗ УЦ стенда кончается через $d дн. (< $ca_warn): новый УЦ — руками, владелец заново ставит доверие" >&2
    return 4
  fi
}

otpechatok() { openssl x509 -in "$out/cert.pem" -noout -fingerprint -sha256 | cut -d= -f2; }

mkdir -p "$out"
case "$mode" in
  srok)
    [ -s "$out/cert.pem" ] || { echo "нет $out/cert.pem" >&2; exit 1; }
    echo "сайт: $(dni_do "$out/cert.pem") дн.; УЦ: $( [ -s "$ca_pem" ] && dni_do "$ca_pem" || echo нет) дн."
    ;;
  proba)
    ensure_ca
    vypusk_v_probu
    sverka "$proba" || exit 1
    echo "проба: выпуск прошёл (SAN: ${ips[*]}; ${days} дн.; цепочка и ключ сверены), рабочий сертификат не менялся"
    proverit_uc
    ;;
  obnovit)
    ensure_ca
    if [ -s "$out/cert.pem" ] && [ -s "$out/key.pem" ] && [ "$(dni_do "$out/cert.pem")" -ge "$renew" ]; then
      echo "не нужно: сайту осталось $(dni_do "$out/cert.pem") дн. (порог $renew)"
    else
      vypusk_v_probu
      sverka "$proba" || { echo "проба не прошла — рабочий сертификат не тронут" >&2; exit 1; }
      zamena
      echo "обновлён: SAN ${ips[*]}, ${days} дн.; отпечаток: $(otpechatok)"
    fi
    proverit_uc
    ;;
  vypusk)
    ensure_ca
    vypusk_v_probu
    sverka "$proba" || exit 1
    zamena
    echo "сертификат: $out/cert.pem (SAN: ${ips[*]}; ${days} дн.; подписан УЦ стенда $ca_pem); отпечаток: $(otpechatok)"
    ;;
esac
