#!/usr/bin/env bash
# Z101 · план А6: локальный сертификат стенда `remlab-test` — SAN = ОБА адреса (основной ZeroTier и запасной LAN), по умолчанию 30 дней.
# Ключ создаётся здесь и остаётся на диске стенда (/mnt/test-sreda/certs, права 600); в репозиторий и в журналы не попадает.
#   infra/test-env/gen-cert.sh <каталог> [IP ...]     # по умолчанию 10.129.102.85 и 192.168.0.44
# Владелец один раз доверяет cert.pem (или принимает предупреждение браузера) — это не публичный сертификат.
set -euo pipefail

out="${1:?каталог для cert.pem/key.pem}"; shift || true
ips=("$@")
[ ${#ips[@]} -gt 0 ] || ips=(10.129.102.85 192.168.0.44)
days="${CERT_DAYS:-30}"

umask 077
mkdir -p "$out"
san=""
for ip in "${ips[@]}"; do
  [[ "$ip" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]] || { echo "не IPv4: $ip" >&2; exit 2; }
  san="${san:+$san,}IP:$ip"
done

openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -sha256 -days "$days" \
  -subj "/O=remlab-test/CN=${ips[0]}" -addext "subjectAltName=$san" \
  -addext "basicConstraints=critical,CA:FALSE" -addext "keyUsage=critical,digitalSignature" -addext "extendedKeyUsage=serverAuth" \
  -keyout "$out/key.pem" -out "$out/cert.pem" 2>/dev/null
chmod 600 "$out/key.pem"; chmod 644 "$out/cert.pem"

# сверка: оба адреса действительно в SAN (без неё сертификат молча подошёл бы только одному адресу)
got=$(openssl x509 -in "$out/cert.pem" -noout -ext subjectAltName)
for ip in "${ips[@]}"; do
  grep -q "IP Address:$ip" <<<"$got" || { echo "в SAN нет $ip" >&2; exit 1; }
done
echo "сертификат: $out/cert.pem (SAN: ${ips[*]}; ${days} дн.); отпечаток: $(openssl x509 -in "$out/cert.pem" -noout -fingerprint -sha256 | cut -d= -f2)"
