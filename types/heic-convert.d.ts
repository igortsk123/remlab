// У `heic-convert` нет своих типов (Z106): описываем только то, что зовём — `convert({ buffer, format, quality })`.
declare module "heic-convert" {
  type Options = { buffer: Buffer | Uint8Array | ArrayBuffer; format: "JPEG" | "PNG"; quality?: number };
  const convert: (options: Options) => Promise<ArrayBuffer | Uint8Array>;
  export default convert;
}
