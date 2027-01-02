export function formatMoney(value) {
  return `₹${Number(value || 0).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
}

export function sumAmounts(items) {
  return items.reduce((cents, item) => cents + Math.round(Number(item.amount || 0) * 100), 0) / 100;
}