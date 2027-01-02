// Module-level snapshot initialized once at load time
export const _baseTimeSnapshot = (() => {
  const now = new Date();
  return { baseMonth: now.getMonth(), baseYear: now.getFullYear() };
})();

export const CATEGORIES = [
  "Food",
  "Travel",
  "Shopping",
  "Home",
  "Bills",
  "Health",
  "Entertainment",
  "Education",
  "Personal Care",
  "Other Expenses",
];

export const CATEGORY_ICONS = {
  Food: "Utensils",
  Travel: "Car",
  Shopping: "ShoppingBag",
  Home: "House",
  Bills: "Lightbulb",
  Health: "Pill",
  Entertainment: "Gamepad2",
  Education: "BookOpen",
  "Personal Care": "SprayCan",
  "Other Expenses": "Package",
};

export const INCOME_ICONS = {
  Salary: "Banknote",
  "Business Income": "BriefcaseBusiness",
  "Freelance Income": "Laptop",
  Investments: "ChartNoAxesCombined",
  Gifts: "Gift",
  "Other Income": "HandCoins",
};

export const DEFAULT_SAVINGS_GOAL = {
  name: "My savings goal",
  target: 0,
  saved: 0,
};

export function getMonthKey(date = new Date()) {
  const d = new Date(date);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

export function getDateInputValue(date) {
  const d = date instanceof Date ? date : new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}