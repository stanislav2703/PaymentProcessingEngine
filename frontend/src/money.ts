export const MAX_CENTS = 9223372036854775807n;

export function toCents(input: string): string {
  const match = /^(\d{1,17})(?:[.,](\d{1,2}))?$/.exec(input.trim());
  if (!match)
    throw new Error(
      "Укажите сумму в долларах США с точностью до двух знаков после запятой.",
    );
  const cents =
    BigInt(match[1]) * 100n + BigInt((match[2] ?? "").padEnd(2, "0"));
  if (cents < 1n || cents > MAX_CENTS)
    throw new Error("Сумма выходит за пределы допустимого диапазона.");
  return cents.toString();
}

const currency = new Intl.NumberFormat("ru-RU", {
  style: "currency",
  currency: "USD",
});

export function dollars(input: string | bigint): string {
  const value = BigInt(input);
  const cents = String(value % 100n).padStart(2, "0");
  return currency
    .formatToParts(value / 100n)
    .map((part) => (part.type === "fraction" ? cents : part.value))
    .join("");
}
