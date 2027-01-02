// Кодек потоков meshopt (EXT_meshopt_compression) для razrez_materiala.py (Z4475): индексы (TRIANGLES) и вершины (ATTRIBUTES, без фильтра).
// Запуск: MESHOPT_DIR=<папка npm-пакета meshoptimizer> node meshopt_kodek.mjs decode|encode <число элементов> <байт на элемент> [TRIANGLES|ATTRIBUTES]
// decode: stdin — сжатый поток, stdout — сырые данные (little-endian); encode: stdin — сырые данные, stdout — сжатый поток. Ничего на диск не пишет.
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';

const [, , rezhim, schetS, razmerS, tipS] = process.argv;
const dir = process.env.MESHOPT_DIR;
const schet = Number(schetS);
const razmer = Number(razmerS);
const tip = tipS || 'TRIANGLES';
if (!dir || !['decode', 'encode'].includes(rezhim) || !(schet > 0) || !(razmer > 0) || !['TRIANGLES', 'ATTRIBUTES'].includes(tip) || (tip === 'TRIANGLES' && ![2, 4].includes(razmer))) {
  process.stderr.write('использование: MESHOPT_DIR=… node meshopt_kodek.mjs decode|encode <число> <байт на элемент> [TRIANGLES|ATTRIBUTES]\n');
  process.exit(2);
}
const vhod = new Uint8Array(readFileSync(0));
let vyhod;
if (rezhim === 'decode') {
  const { MeshoptDecoder } = await import(pathToFileURL(dir + '/meshopt_decoder.mjs').href);
  await MeshoptDecoder.ready;
  vyhod = new Uint8Array(schet * razmer);
  MeshoptDecoder.decodeGltfBuffer(vyhod, schet, razmer, vhod, tip, 'NONE');
} else {
  if (vhod.length !== schet * razmer) {
    process.stderr.write(`ожидалось ${schet * razmer} байт, получено ${vhod.length}\n`);
    process.exit(2);
  }
  const { MeshoptEncoder } = await import(pathToFileURL(dir + '/meshopt_encoder.js').href);
  await MeshoptEncoder.ready;
  vyhod = MeshoptEncoder.encodeGltfBuffer(vhod, schet, razmer, tip);
}
await new Promise((resolve, reject) => process.stdout.write(Buffer.from(vyhod.buffer, vyhod.byteOffset, vyhod.length), (e) => (e ? reject(e) : resolve())));
