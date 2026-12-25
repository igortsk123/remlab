// Знак «R» плиткой — один на боковую панель, верх телефона и вход (d1, круг 1 п.2 и круг 2 п.1).

export function BrandMark({ className = "size-6 text-sm" }: { className?: string }) {
  return (
    <span aria-hidden className={`flex shrink-0 items-center justify-center rounded-md bg-brand-solid font-semibold text-white ${className}`}>
      R
    </span>
  );
}
