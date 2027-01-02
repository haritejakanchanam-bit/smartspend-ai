import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import "./App.css";
import { apiRequest, login as apiLogin, register as apiRegister, fetchAIInsights } from "./api.js";
import TaxPage from "./TaxPage.jsx";
import PrivacyCentre from "./PrivacyCentre.jsx";
import {
  LayoutDashboard,
  Receipt,
  LineChart,
  Sparkles,
  Target,
  Trophy,
  Settings,
  LogOut,
  Wallet,
  TrendingUp,
  CreditCard,
  PiggyBank,
  Plus,
  Pencil,
  Trash2,
  X,
  Utensils,
  Car,
  ShoppingBag,
  Coins,
  Calendar,
  House,
  Lightbulb,
  Pill,
  Gamepad2,
  BookOpen,
  SprayCan,
  Package,
  Banknote,
  BriefcaseBusiness,
  Laptop,
  ChartNoAxesCombined,
  Gift,
  HandCoins,
  FileText,
  Menu,
  ShieldCheck,
} from "lucide-react";

/* =========================================================
   SMARTSPEND AI
   Complete frontend application
========================================================= */

// Module-level snapshot initialized once at load time
const _baseTimeSnapshot = (() => {
  const now = new Date();
  return { baseMonth: now.getMonth(), baseYear: now.getFullYear() };
})();

const CATEGORIES = [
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

const CATEGORY_ICONS = {
  Food: <Utensils size={17} />,
  Travel: <Car size={17} />,
  Shopping: <ShoppingBag size={17} />,
  Home: <House size={17} />,
  Bills: <Lightbulb size={17} />,
  Health: <Pill size={17} />,
  Entertainment: <Gamepad2 size={17} />,
  Education: <BookOpen size={17} />,
  "Personal Care": <SprayCan size={17} />,
  "Other Expenses": <Package size={17} />,
};

const INCOME_ICONS = {
  Salary: <Banknote size={17} />,
  "Business Income": <BriefcaseBusiness size={17} />,
  "Freelance Income": <Laptop size={17} />,
  Investments: <ChartNoAxesCombined size={17} />,
  Gifts: <Gift size={17} />,
  "Other Income": <HandCoins size={17} />,
};

const DEFAULT_SAVINGS_GOAL = {
  name: "My savings goal",
  target: 0,
  saved: 0,
};

function formatMoney(value) {
  return `₹${Number(value || 0).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
}

function sumAmounts(items) {
  return items.reduce((cents, item) => cents + Math.round(Number(item.amount || 0) * 100), 0) / 100;
}

function getMonthKey(date = new Date()) {
  const d = new Date(date);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

function getDateInputValue(date) {
  const d = date instanceof Date ? date : new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function App() {
  /* =========================================================
     GLOBAL STATE
  ========================================================= */

  const [activePage, setActivePage] = useState("Dashboard");
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);
  const [notice, setNotice] = useState(null);
  const [authUser, setAuthUser] = useState(null);
  const [authReady, setAuthReady] = useState(false);
  const [authBusy, setAuthBusy] = useState(false);
  const [authMessage, setAuthMessage] = useState("");
  const [authMode, setAuthMode] = useState("login");
  const [mfaRequired, setMfaRequired] = useState(false);
  const [authForm, setAuthForm] = useState({ name: "", email: "", password: "", privacyAgreed: false, mfaCode: "" });
  const [recoveryForm, setRecoveryForm] = useState({ email: "", password: "", confirmPassword: "" });
  const [recoveryToken, setRecoveryToken] = useState(null);
  const [recoveryStep, setRecoveryStep] = useState("request");
  const [expenses, setExpenses] = useState([]);
  const [incomeTransactions, setIncomeTransactions] = useState([]);
  const [expenseCategories, setExpenseCategories] = useState([]);
  const [incomeCategories, setIncomeCategories] = useState([]);

  const [monthlyBudget, setMonthlyBudget] = useState(0);
  const [savingsGoal, setSavingsGoal] = useState(DEFAULT_SAVINGS_GOAL);
  const [financialSettingsSaving, setFinancialSettingsSaving] = useState(false);

  const [showExpenseModal, setShowExpenseModal] = useState(false);
  const [showBudgetModal, setShowBudgetModal] = useState(false);
  const [showGoalModal, setShowGoalModal] = useState(false);
  const [showCategoryModal, setShowCategoryModal] = useState(false);
  const [editingCategory, setEditingCategory] = useState(null);
  const [categoryForm, setCategoryForm] = useState({ name: "", kind: "expense", description: "" });
  const [categorySaving, setCategorySaving] = useState(false);

  const [editingExpense, setEditingExpense] = useState(null);
  const [transactionKind, setTransactionKind] = useState("expense");
  const [selectedCategory, setSelectedCategory] = useState(null);
  const [categorySummary, setCategorySummary] = useState(null);
  const [categoryTransactions, setCategoryTransactions] = useState([]);
  const [categoryTotalCount, setCategoryTotalCount] = useState(0);
  const [categoryFilter, setCategoryFilter] = useState("all");
  const [categorySearch, setCategorySearch] = useState("");
  const [categoryPage, setCategoryPage] = useState(0);
  const [transactionBusy, setTransactionBusy] = useState(false);
  const [categoryBusy, setCategoryBusy] = useState(false);
  const [customStart, setCustomStart] = useState("");
  const [customEnd, setCustomEnd] = useState("");

  const [expenseForm, setExpenseForm] = useState({
    amount: "",
    category_id: "",
    kind: "expense",
    description: "",
      date: getDateInputValue(),
  });

  const [budgetValue, setBudgetValue] = useState(String(monthlyBudget));

  const [goalForm, setGoalForm] = useState({
    name: savingsGoal.name,
    target: String(savingsGoal.target),
    saved: String(savingsGoal.saved),
  });

  const refreshTransactions = useCallback(async () => {
    const fetchAll = async (kind) => {
      const first = await apiRequest(
        `/transactions?kind=${kind}&limit=100&offset=0`
      );
      const pageCount = Math.ceil(
        Math.max(Number(first.total || 0) - first.items.length, 0) / 100
      );
      const pages = await Promise.all(
        Array.from({ length: pageCount }, (_, index) =>
          apiRequest(
            `/transactions?kind=${kind}&limit=100&offset=${(index + 1) * 100}`
          )
        )
      );
      return [...first.items, ...pages.flatMap((page) => page.items)];
    };

    const [expenseItems, incomeItems] = await Promise.all([
      fetchAll("expense"),
      fetchAll("income"),
    ]);

    const normalize = (item) => ({
      ...item,
      category: item.category_name,
      date: item.transaction_date || item.created_at,
      description: item.description || "",
    });

    setExpenses(expenseItems.map(normalize));
    setIncomeTransactions(incomeItems.map(normalize));
  }, []);

  // Restore the signed-in user from the HttpOnly session cookie.
  useEffect(() => {
    let active = true;

    apiRequest("/auth/me")
      .then((user) => {
        if (active) setAuthUser(user);
      })
      .catch(() => {
        if (active) setAuthUser(null);
      })
      .finally(() => {
        if (active) Promise.resolve().then(() => setAuthReady(true));
      });

    return () => {
      active = false;
    };
  }, []);

  // Handle recovery tokens from URL hash fragments
  useEffect(() => {
    const handleHashChange = () => {
      const hash = window.location.hash.slice(1);
      const params = new URLSearchParams(hash);
      if (params.has("verify_token")) {
        setRecoveryToken(params.get("verify_token"));
        setRecoveryStep("verify");
        setAuthMode("verify");
      } else if (params.has("reset_token")) {
        setRecoveryToken(params.get("reset_token"));
        setRecoveryStep("reset");
        setAuthMode("reset");
      } else if (params.has("email_change_token")) {
        setRecoveryToken(params.get("email_change_token"));
        setRecoveryStep("email_change");
        setAuthMode("email_change");
      }
    };
    handleHashChange();
    window.addEventListener("hashchange", handleHashChange);
    return () => window.removeEventListener("hashchange", handleHashChange);
  }, []);

  // Load the user's data whenever a session is established.
  const userDataMountedRef = useRef(false);
  useEffect(() => {
    if (!authUser) {
      return;
    }

    let active = true;
    userDataMountedRef.current = true;

    const loadUserData = async () => {
      try {
        const [expensesResult, incomesResult, budgetResult, goalResult] =
          await Promise.all([
            apiRequest("/categories?kind=expense"),
            apiRequest("/categories?kind=income"),
            apiRequest("/budgets/current"),
            apiRequest("/savings-goal"),
          ]);

        if (!active) return;

        setExpenseCategories(expensesResult);
        setIncomeCategories(incomesResult);

        const budget = Number(budgetResult.amount || 0);
        setMonthlyBudget(budget);
        setBudgetValue(String(budget));

        const savedGoal = goalResult.goal;
        const goal = savedGoal
          ? {
              name: savedGoal.name,
              target: Number(savedGoal.target),
              saved: Number(savedGoal.saved),
            }
          : DEFAULT_SAVINGS_GOAL;

        setSavingsGoal(goal);
        setGoalForm({
          name: goal.name,
          target: String(goal.target),
          saved: String(goal.saved),
        });

        await refreshTransactions();
      } catch (error) {
        if (active) {
          setAuthMessage(
            error.message || "Could not load your saved money activity."
          );
          setAuthUser(null);
        }
      } finally {
        if (active) setAuthReady(true);
      }
    };

    loadUserData();

    return () => {
      active = false;
    };
  }, [authUser, refreshTransactions]);

  const currentMonthIncomeEntries = useMemo(() => {
    const month = getMonthKey();
    return incomeTransactions.filter((item) => getMonthKey(item.date) === month);
  }, [incomeTransactions]);
  const currentMonthIncome = useMemo(() => sumAmounts(currentMonthIncomeEntries), [currentMonthIncomeEntries]);
  const usingSavedIncomeSetting = currentMonthIncomeEntries.length === 0 && Number(authUser?.monthly_income || 0) > 0;
  const monthlyIncome = currentMonthIncomeEntries.length > 0 ? currentMonthIncome : Number(authUser?.monthly_income || 0);

  useEffect(() => {
    if (!notice) return undefined;
    const timeout = window.setTimeout(() => setNotice(null), 4000);
    return () => window.clearTimeout(timeout);
  }, [notice]);

  /* =========================================================
     CALCULATIONS
  ========================================================= */

  const currentMonthExpenses = useMemo(() => {
    const currentMonth = getMonthKey();

    return expenses.filter(
      (expense) => getMonthKey(expense.date) === currentMonth
    );
  }, [expenses]);

  const totalSpent = useMemo(() => {
    return sumAmounts(currentMonthExpenses);
  }, [currentMonthExpenses]);

  const totalBalance = Math.max(
    monthlyIncome - totalSpent,
    0
  );

  const savings = totalBalance;

  const savingsRate =
    monthlyIncome > 0
      ? Math.min((savings / monthlyIncome) * 100, 100)
      : 0;

  const budgetRemaining = Math.max(
    monthlyBudget - totalSpent,
    0
  );

  const budgetUsedPercent =
    monthlyBudget > 0
      ? Math.min((totalSpent / monthlyBudget) * 100, 100)
      : 0;

  const categoryTotals = useMemo(() => {
    const totals = {};
    [...CATEGORIES, ...expenseCategories.map((category) => category.name)].forEach((category) => { totals[category] = 0; });

    currentMonthExpenses.forEach((expense) => {
      totals[expense.category] = Math.round(((totals[expense.category] || 0) + Number(expense.amount || 0)) * 100) / 100;
    });

    return totals;
  }, [currentMonthExpenses, expenseCategories]);

  const highestCategory = useMemo(() => {
    const [category, amount] = Object.entries(categoryTotals).sort((a, b) => b[1] - a[1])[0] || ["Food", 0];
    return { category, amount };
  }, [categoryTotals]);

  const transactionCount = currentMonthExpenses.length;

  const dailyAverage = totalSpent / 30;

  /* =========================================================
     NAVIGATION
  ========================================================= */

  const navigate = (page) => {
    setActivePage(page);
    setMobileSidebarOpen(false);
    window.scrollTo({
      top: 0,
      behavior: "smooth",
    });
  };

  const showNotice = (message, type = "success") => {
    setNotice({ message, type, id: Date.now() });
  };

  /* =========================================================
     EXPENSE FUNCTIONS
  ========================================================= */

  const openAddExpense = (kind = "expense") => {
    // Button handlers pass their click event when this function is supplied
    // directly to onClick. Normalize it so only supported transaction kinds
    // enter React state or the JSON request body.
    const normalizedKind = kind === "income" ? "income" : "expense";
    setTransactionKind(normalizedKind);
    setEditingExpense(null);
    setExpenseForm({
      amount: "",
      category_id: String((normalizedKind === "income" ? incomeCategories : expenseCategories).find((item) => item.is_active)?.id || ""),
      kind: normalizedKind,
      description: "",
      date: getDateInputValue(),
    });
    setShowExpenseModal(true);
  };

  const openEditExpense = (expense) => {
    setEditingExpense(expense);

    setExpenseForm({
      amount: String(expense.amount),
      category_id: String(expense.category_id),
      kind: expense.kind || "expense",
      description: expense.description,
      date: expense.transaction_date || (expense.date ? getDateInputValue(new Date(expense.date)) : getDateInputValue()),
    });
    setTransactionKind(expense.kind || "expense");
    setShowExpenseModal(true);
  };

  const closeExpenseModal = () => {
    setShowExpenseModal(false);
    setEditingExpense(null);
  };

  const saveExpense = async (event) => {
    event.preventDefault();

    const amountText = String(expenseForm.amount).trim();
    const amount = Number(amountText);

    if (!/^\d+(\.\d{1,2})?$/.test(amountText) || !Number.isFinite(amount) || amount <= 0) {
      showNotice("Enter an amount above zero, with no more than two digits after the decimal point.", "error");
      return;
    }

    if (!expenseForm.description.trim()) {
      showNotice("Add a short note, like lunch or bus fare.", "error");
      return;
    }

    if (!expenseForm.date) {
      showNotice("Choose the day you spent this money.", "error");
      return;
    }

    const selectedDate = new Date(`${expenseForm.date}T12:00:00`);
    if (Number.isNaN(selectedDate.getTime())) {
      showNotice("That date does not look right. Please choose another.", "error");
      return;
    }

    if (!expenseForm.category_id) {
      showNotice("Choose a category before saving.", "error");
      return;
    }
    setTransactionBusy(true);
    try {
      const body = {
        amount: amount.toFixed(2),
        category_id: Number(expenseForm.category_id),
        description: expenseForm.description.trim(),
        transaction_date: expenseForm.date,
      };
      if (editingExpense) {
        await apiRequest(`/transactions/${transactionKind}/${editingExpense.id}`, {
          method: "PATCH", body: JSON.stringify(body),
        });
      } else {
        await apiRequest("/transactions", {
          method: "POST", body: JSON.stringify({ ...body, kind: transactionKind }),
        });
      }
      await Promise.all([refreshTransactions(), selectedCategory ? openCategory(selectedCategory) : Promise.resolve()]);
      closeExpenseModal();
      showNotice(editingExpense ? "Your change has been saved." : `${transactionKind === "income" ? "Money received" : "Spending"} saved.`);
    } catch (error) {
      showNotice(error.message || "Could not save this transaction. Please try again.", "error");
    } finally {
      setTransactionBusy(false);
    }
  };

  const deleteExpense = async (id, kind = "expense") => {
    const confirmed = window.confirm(
      "Delete this expense? You cannot bring it back later."
    );

    if (!confirmed) return;

    apiRequest(`/transactions/${kind}/${id}`, { method: "DELETE" })
      .then(async () => {
        await Promise.all([refreshTransactions(), selectedCategory ? openCategory(selectedCategory) : Promise.resolve()]);
        showNotice(kind === "income" ? "Income entry deleted." : "Spending entry deleted.");
      })
      .catch((error) => showNotice(error.message || "Could not delete this entry.", "error"));
  };

  const openCategory = async (category) => {
    setSelectedCategory(category);
    setCategoryBusy(true);
    try {
      const now = new Date();
      const summaryParams = new URLSearchParams({ start_date: getDateInputValue(new Date(now.getFullYear(), now.getMonth(), 1)), end_date: getDateInputValue(now) });
      const summary = await apiRequest(`/categories/${category.id}/summary?${summaryParams}`, {});
      setCategorySummary(summary);
      setCategoryFilter("month");
      setCategorySearch("");
      setCategoryPage(0);
      const query = new URLSearchParams({ kind: category.kind, category_id: String(category.id), limit: "100", offset: "0" });
      if (category.kind === "expense" || category.kind === "income") {
        const now = new Date();
        query.set("start_date", getDateInputValue(new Date(now.getFullYear(), now.getMonth(), 1)));
        query.set("end_date", getDateInputValue(now));
      }
      const result = await apiRequest(`/transactions?${query}`, {});
      setCategoryTransactions(result.items);
      setCategoryTotalCount(result.total);
    } catch (error) {
      showNotice(error.message || "Could not load this category.", "error");
      setSelectedCategory(null);
    } finally {
      setCategoryBusy(false);
    }
  };

  const handleAuth = async (event) => {
    event.preventDefault();
    setAuthBusy(true);
    setAuthMessage("");
    try {
      if (authMode === "register") {
        await apiRegister(authForm.name.trim(), authForm.email.trim(), authForm.password);
      }
      const result = await apiLogin(authForm.email.trim(), authForm.password, authForm.mfaCode);
      setAuthUser(result.user);
    } catch (error) {
      if ((error.message || "").includes("Multi-factor")) {
        setMfaRequired(true);
        setAuthMessage("Enter the 6-digit code from your authenticator app, then sign in again.");
        return;
      }
      setAuthMessage(error.message || "Could not sign in. Check your details and try again.");
    } finally {
      setAuthBusy(false);
    }
  };

  const handleRecovery = async (event) => {
    event.preventDefault();
    setAuthBusy(true);
    setAuthMessage("");
    try {
      if (authMode === "reset") {
        if (recoveryForm.password !== recoveryForm.confirmPassword) {
          setAuthMessage("Passwords do not match.");
          setAuthBusy(false);
          return;
        }
        await apiRequest("/auth/password-reset/confirm", {
          method: "POST",
          body: JSON.stringify({ token: recoveryToken, new_password: recoveryForm.password }),
        });
        setAuthMessage("Password updated. Please sign in with your new password.");
        setAuthMode("login");
        setRecoveryForm({ email: "", password: "", confirmPassword: "" });
        setRecoveryToken(null);
        setRecoveryStep("request");
      } else if (authMode === "verify") {
        await apiRequest("/auth/email-verification/confirm", {
          method: "POST",
          body: JSON.stringify({ token: recoveryToken }),
        });
        setAuthMessage("Email verified. You can now sign in.");
        setAuthMode("login");
        setRecoveryToken(null);
        setRecoveryStep("request");
      } else if (authMode === "email_change") {
        await apiRequest("/auth/email-change/confirm", {
          method: "POST",
          body: JSON.stringify({ token: recoveryToken }),
        });
        setAuthMessage("Email changed. Please sign in with your new email.");
        setAuthMode("login");
        setRecoveryToken(null);
        setRecoveryStep("request");
      }
    } catch (error) {
      setAuthMessage(error.message || "Could not complete the request.");
    } finally {
      setAuthBusy(false);
    }
  };

  const openAddCategory = (kind) => {
    setEditingCategory(null);
    setCategoryForm({ name: "", kind, description: "" });
    setShowCategoryModal(true);
  };

  const openEditCategory = (category) => {
    setEditingCategory(category);
    setCategoryForm({ name: category.name, kind: category.kind, description: category.description || "" });
    setShowCategoryModal(true);
  };

  const toggleCategoryActive = async (category) => {
    try {
      await apiRequest(`/categories/${category.id}`, {
        method: "PATCH",
        body: JSON.stringify({ is_active: !category.is_active }),
      });
      const categories = await apiRequest(`/categories?kind=${category.kind}`, {});
      if (category.kind === "income") setIncomeCategories(categories);
      else setExpenseCategories(categories);
      if (category.is_active && selectedCategory?.id === category.id) setSelectedCategory(null);
      showNotice(category.is_active ? "Group hidden. You can show it again in Settings." : "Group is visible again.");
    } catch (error) {
      showNotice(error.message || "Could not update this group.", "error");
    }
  };

  const saveCategory = async (event) => {
    event.preventDefault();
    if (!categoryForm.name.trim()) {
      showNotice("Enter a name for this group.", "error");
      return;
    }
    setCategorySaving(true);
    try {
      if (editingCategory) {
        await apiRequest(`/categories/${editingCategory.id}`, {
          method: "PATCH",
          body: JSON.stringify({ name: categoryForm.name.trim(), description: (categoryForm.description || "").trim() }),
        });
        const categories = await apiRequest(`/categories?kind=${editingCategory.kind}`, {});
        if (editingCategory.kind === "income") setIncomeCategories(categories);
        else setExpenseCategories(categories);
        setShowCategoryModal(false);
        setEditingCategory(null);
        showNotice("Your group has been updated.");
        return;
      }
      await apiRequest("/categories", {
        method: "POST",
        body: JSON.stringify({ name: categoryForm.name.trim(), kind: categoryForm.kind, icon_key: categoryForm.kind === "income" ? "HandCoins" : "Package", description: "" }),
      });
      const categories = await apiRequest(`/categories?kind=${categoryForm.kind}`, {});
      if (categoryForm.kind === "income") setIncomeCategories(categories);
      else setExpenseCategories(categories);
      setShowCategoryModal(false);
      showNotice("Your new group has been added.");
    } catch (error) {
      showNotice(error.message || "Could not save this group.", "error");
    } finally {
      setCategorySaving(false);
    }
  };

  /* =========================================================
     BUDGET
  ========================================================= */

  const openBudgetModal = () => {
    setBudgetValue(String(monthlyBudget));
    setShowBudgetModal(true);
  };

  const saveBudget = async (event) => {
    event.preventDefault();

    const value = Number(budgetValue);

    if (!Number.isFinite(value) || value <= 0) {
      showNotice("Enter a spending limit greater than zero.", "error");
      return;
    }

    setFinancialSettingsSaving(true);
    try {
      const saved = await apiRequest("/budgets/current", {
        method: "PUT",
        body: JSON.stringify({ amount: value.toFixed(2) }),
      });
      setMonthlyBudget(Number(saved.amount));
      setBudgetValue(saved.amount);
      setShowBudgetModal(false);
      showNotice("Your spending limit has been saved to your account.");
    } catch (error) {
      showNotice(error.message || "Could not save your spending limit.", "error");
    } finally {
      setFinancialSettingsSaving(false);
    }
  };

  /* =========================================================
     SAVINGS GOAL
  ========================================================= */

  const openGoalModal = () => {
    setGoalForm({
      name: savingsGoal.name,
      target: String(savingsGoal.target),
      saved: String(savingsGoal.saved),
    });

    setShowGoalModal(true);
  };

  const saveGoal = async (event) => {
    event.preventDefault();

    const target = Number(goalForm.target);
    const saved = Number(goalForm.saved);

    if (!goalForm.name.trim()) {
      showNotice("Give your savings goal a name.", "error");
      return;
    }

    if (!Number.isFinite(target) || target <= 0) {
      showNotice("Enter the total amount you hope to save.", "error");
      return;
    }

    if (!Number.isFinite(saved) || saved < 0) {
      showNotice("Enter how much you have saved so far.", "error");
      return;
    }

    if (saved > target) {
      showNotice("The amount saved so far cannot be greater than your goal.", "error");
      return;
    }

    setFinancialSettingsSaving(true);
    try {
      const result = await apiRequest("/savings-goal", {
        method: "PUT",
        body: JSON.stringify({ name: goalForm.name.trim(), target: target.toFixed(2), saved: saved.toFixed(2) }),
      });
      const goal = result.goal;
      setSavingsGoal({ name: goal.name, target: Number(goal.target), saved: Number(goal.saved) });
      setShowGoalModal(false);
      showNotice("Your savings goal has been saved to your account.");
    } catch (error) {
      showNotice(error.message || "Could not save your savings goal.", "error");
    } finally {
      setFinancialSettingsSaving(false);
    }
  };

  /* =========================================================
     LOGOUT
  ========================================================= */

  const clearSessionLocally = () => {
    setAuthUser(null);
    setAuthMode("login");
    setExpenses([]);
    setIncomeTransactions([]);
    setExpenseCategories([]);
    setIncomeCategories([]);
    setMonthlyBudget(0);
    setSavingsGoal(DEFAULT_SAVINGS_GOAL);
    setSelectedCategory(null);
    setMobileSidebarOpen(false);
  };

  const logout = () => {
    apiRequest("/auth/logout", { method: "POST" }).catch(() => {});
    clearSessionLocally();
    showNotice("You have signed out.");
  };

  // api.js dispatches this on any non-auth 401 (expired/invalidated
  // session). Clear local state only — calling the logout API here would
  // 401 again and loop. Returning to the auth screen is the safe response.
  useEffect(() => {
    const onSessionExpired = () => {
      clearSessionLocally();
      showNotice("Your session has expired. Please sign in again.", "error");
    };
    window.addEventListener("smartspend:session-expired", onSessionExpired);
    return () => window.removeEventListener("smartspend:session-expired", onSessionExpired);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const loadCategoryTransactions = async (period = categoryFilter, page = 0, search = categorySearch) => {
    if (!selectedCategory) return;
    const today = new Date();
    const day = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    let start = "";
    let end = day(today);
    if (period === "all") end = "";
    if (period === "today") start = end;
    if (period === "week") {
      const weekStart = new Date(today);
      weekStart.setDate(today.getDate() - ((today.getDay() + 6) % 7));
      start = day(weekStart);
    }
    if (period === "month") start = day(new Date(today.getFullYear(), today.getMonth(), 1));
    if (period === "last_month") {
      start = day(new Date(today.getFullYear(), today.getMonth() - 1, 1));
      end = day(new Date(today.getFullYear(), today.getMonth(), 0));
    }
    if (period === "custom") {
      start = customStart;
      end = customEnd;
      if (!start || !end) {
        showNotice("Choose both a start day and an end day.", "error");
        return;
      }
    }
    const query = new URLSearchParams({ kind: selectedCategory.kind, category_id: String(selectedCategory.id), limit: "20", offset: String(page * 20) });
    if (start) query.set("start_date", start);
    if (end) query.set("end_date", end);
    if (search.trim()) query.set("search", search.trim());
    try {
      setCategoryBusy(true);
      const result = await apiRequest(`/transactions?${query}`, {});
      setCategoryTransactions(result.items);
      setCategoryTotalCount(result.total);
      setCategoryPage(page);
    } catch (error) {
      showNotice(error.message || "Could not load these transactions.", "error");
    } finally {
      setCategoryBusy(false);
    }
  };

  /* =========================================================
     PAGE TITLE
  ========================================================= */

  const pageTitle =
    activePage === "Dashboard"
      ? "Dashboard"
      : ({ Expenses: "My Spending", Analytics: "Charts & Totals", "AI Insights": "Helpful Tips", Budget: "Spending Limit", "Savings Goals": "Savings Goal", Tax: "Tax Management", "Privacy Centre": "Privacy Centre" }[activePage] || activePage);

  if (!authReady) return <div className="auth-screen"><div className="auth-card">Loading your saved money activity…</div></div>;
  if (!authUser) return (
    <AuthScreen
      mode={authMode}
      form={authForm}
      message={authMessage}
      busy={authBusy}
      onChange={setAuthForm}
      onSubmit={handleAuth}
      onModeChange={(mode) => { setAuthMode(mode); setAuthMessage(""); setMfaRequired(false); }}
      showMfaCode={mfaRequired}
      recoveryForm={recoveryForm}
      setRecoveryForm={setRecoveryForm}
      recoveryToken={recoveryToken}
      recoveryStep={recoveryStep}
      onRecoverySubmit={handleRecovery}
      onBackToLogin={() => { setAuthMode("login"); setAuthMessage(""); setMfaRequired(false); }}
    />
  );

  return (
    <div className="app-shell">

      {/* =====================================================
          SIDEBAR
      ===================================================== */}

      <aside className={`sidebar${mobileSidebarOpen ? " mobile-open" : ""}`}>

        <div className="brand">
          <div className="brand-icon">
            <Sparkles size={20} />
          </div>

          <div className="brand-info">
            <div className="brand-header-row">
              <span className="brand-name">SmartSpend</span>
              <span className="brand-badge">AI</span>
            </div>
            <span className="brand-tagline">Your money, made simple</span>
          </div>
        </div>

        <nav className="sidebar-nav">

          <NavItem
            icon={<LayoutDashboard size={18} />}
            label="Dashboard"
            testId="nav-dashboard"
            active={activePage === "Dashboard"}
            onClick={() => navigate("Dashboard")}
          />

          <NavItem
            icon={<Receipt size={18} />}
            label="My Spending"
            testId="nav-expenses"
            active={activePage === "Expenses"}
            onClick={() => navigate("Expenses")}
          />

          <NavItem
            icon={<LineChart size={18} />}
            label="Charts & Totals"
            testId="nav-analytics"
            active={activePage === "Analytics"}
            onClick={() => navigate("Analytics")}
          />

          <NavItem
            icon={<Sparkles size={18} />}
            label="Helpful Tips"
            testId="nav-ai-insights"
            badge="Tips"
            active={activePage === "AI Insights"}
            onClick={() => navigate("AI Insights")}
          />

          <NavItem
            icon={<Target size={18} />}
            label="Spending Limit"
            testId="nav-budget"
            active={activePage === "Budget"}
            onClick={() => navigate("Budget")}
          />

          <NavItem
            icon={<Trophy size={18} />}
            label="Savings Goal"
            testId="nav-savings-goals"
            active={activePage === "Savings Goals"}
            onClick={() => navigate("Savings Goals")}
          />

          <NavItem
            icon={<FileText size={18} />}
            label="Tax"
            testId="nav-tax"
            active={activePage === "Tax"}
            onClick={() => navigate("Tax")}
          />

          <NavItem
            icon={<ShieldCheck size={18} />}
            label="Privacy Centre"
            testId="nav-privacy-centre"
            active={activePage === "Privacy Centre"}
            onClick={() => navigate("Privacy Centre")}
          />

        </nav>

        <div className="sidebar-bottom">

          <NavItem
            icon={<Settings size={18} />}
            label="Settings"
            testId="nav-settings"
            active={activePage === "Settings"}
            onClick={() => navigate("Settings")}
          />

          <button
            className="nav-item logout-button"
            onClick={logout}
          >
            <span className="nav-icon"><LogOut size={18} /></span>
            <span className="nav-label">Logout</span>
          </button>

        </div>

      </aside>

      {/* Sibling overlay (outside the transformed aside, so `position: fixed`
          is relative to the viewport and it never covers sidebar controls) */}
      <div
        className={`mobile-sidebar-overlay${mobileSidebarOpen ? " open" : ""}`}
        aria-hidden="true"
        onClick={() => setMobileSidebarOpen(false)}
      />

      {/* =====================================================
          MAIN CONTENT
      ===================================================== */}

      <main className="main-content">

        {/* TOP HEADER */}

        <header className="top-header">

          <div className="header-left">
            <button
              type="button"
              className="menu-toggle"
              data-testid="menu-button"
              aria-label={mobileSidebarOpen ? "Close menu" : "Open menu"}
              aria-expanded={mobileSidebarOpen}
              onClick={() => setMobileSidebarOpen((open) => !open)}
            >
              <Menu size={20} />
            </button>

            <div className="welcome">
              <span className="welcome-text">Welcome back, {authUser.name}</span>
              <span className="live-status-pill">
                <span className="status-dot"></span> Ready
              </span>
            </div>

            <h1>
              {pageTitle}
            </h1>
          </div>

          <div className="header-right">
            <button
              type="button"
              className="primary-button quick-add-btn"
              data-testid="add-spending-button"
              onClick={openAddExpense}
            >
              <Plus size={16} />
                <span>Add Spending</span>
            </button>

            <div className="profile">
              <div className="profile-avatar-wrap">
                <div className="profile-avatar">
                  S
                </div>
                <span className="profile-online-badge"></span>
              </div>

              <div>
                <strong>{authUser.name}</strong>
                <span>{authUser.email}</span>
              </div>
            </div>
          </div>

        </header>

        {notice && (
          <div className={`app-notice ${notice.type}`} role={notice.type === "error" ? "alert" : "status"} aria-live="polite" key={notice.id}>
            {notice.message}
            <button type="button" onClick={() => setNotice(null)} aria-label="Close message"><X size={15} /></button>
          </div>
        )}

        {/* ===================================================
            DASHBOARD
        =================================================== */}

        {activePage === "Dashboard" && (
          <DashboardPage
            userName={authUser.name}
            totalBalance={totalBalance}
            monthlyIncome={monthlyIncome}
            usingSavedIncomeSetting={usingSavedIncomeSetting}
            totalSpent={totalSpent}
            savings={savings}
            savingsRate={savingsRate}
            expenses={currentMonthExpenses}
            categoryTotals={categoryTotals}
            highestCategory={highestCategory}
            savingsGoal={savingsGoal}
            onAddExpense={openAddExpense}
            onEditExpense={openEditExpense}
            onDeleteExpense={deleteExpense}
            onEditGoal={openGoalModal}
            onOpenCategory={openCategory}
            expenseCategories={expenseCategories.filter((category) => category.is_active)}
          />
        )}

        {/* ===================================================
            EXPENSES
        =================================================== */}

        {activePage === "Expenses" && (
          <ExpensesPage
            expenses={expenses}
            onAddExpense={openAddExpense}
            onEditExpense={openEditExpense}
            onDeleteExpense={deleteExpense}
            incomeTransactions={incomeTransactions}
            expenseCategories={expenseCategories.filter((category) => category.is_active)}
            incomeCategories={incomeCategories.filter((category) => category.is_active)}
            onOpenCategory={openCategory}
            onAddIncome={() => openAddExpense("income")}
            onAddCategory={openAddCategory}
          />
        )}

        {/* ===================================================
            ANALYTICS
        =================================================== */}

        {activePage === "Analytics" && (
          <AnalyticsPage
            expenses={expenses}
            totalSpent={totalSpent}
            categoryTotals={categoryTotals}
            highestCategory={highestCategory}
            transactionCount={transactionCount}
            dailyAverage={dailyAverage}
          />
        )}

        {/* ===================================================
            AI INSIGHTS
        =================================================== */}

        {activePage === "AI Insights" && (
          <AIInsightsPage
            totalSpent={totalSpent}
            monthlyIncome={monthlyIncome}
            monthlyBudget={monthlyBudget}
            budgetRemaining={budgetRemaining}
            highestCategory={highestCategory}
            categoryTotals={categoryTotals}
            savingsRate={savingsRate}
          />
        )}

        {/* ===================================================
            BUDGET
        =================================================== */}

        {activePage === "Budget" && (
          <BudgetPage
            monthlyBudget={monthlyBudget}
            totalSpent={totalSpent}
            budgetRemaining={budgetRemaining}
            budgetUsedPercent={budgetUsedPercent}
            categoryTotals={categoryTotals}
            onEditBudget={openBudgetModal}
          />
        )}

        {/* ===================================================
            SAVINGS GOALS
        =================================================== */}

        {activePage === "Savings Goals" && (
          <SavingsGoalsPage
            savingsGoal={savingsGoal}
            onEditGoal={openGoalModal}
          />
        )}

        {activePage === "Tax" && <TaxPage />}

        {/* ===================================================
            SETTINGS
        =================================================== */}

        {activePage === "Settings" && (
          <SettingsPage
            monthlyIncome={monthlyIncome}
            usingSavedIncomeSetting={usingSavedIncomeSetting}
            expenseCategories={expenseCategories}
            incomeCategories={incomeCategories}
            onEditCategory={openEditCategory}
            onToggleCategoryActive={toggleCategoryActive}
            mfaEnabled={Boolean(authUser?.mfa_enabled)}
            onSessionCleared={() => {
              clearSessionLocally();
              showNotice("Two-factor authentication was disabled. Sign in again.");
            }}
          />
        )}

        {activePage === "Privacy Centre" && (
          <PrivacyCentre
            user={authUser}
            onUserChange={(updatedUser) => setAuthUser(updatedUser)}
            onAccountDeleted={() => {
              clearSessionLocally();
              navigate("Dashboard");
              showNotice("Your account was deleted.");
            }}
          />
        )}

        {selectedCategory && (
          <CategoryDetail
            category={selectedCategory}
            summary={categorySummary}
            transactions={categoryTransactions}
            totalCount={categoryTotalCount}
            period={categoryFilter}
            search={categorySearch}
            page={categoryPage}
            busy={categoryBusy}
            customStart={customStart}
            customEnd={customEnd}
            onClose={() => setSelectedCategory(null)}
            onPeriodChange={(value) => { setCategoryFilter(value); loadCategoryTransactions(value, 0); }}
            onSearchChange={(value) => { setCategorySearch(value); loadCategoryTransactions(categoryFilter, 0, value); }}
            onCustomStart={setCustomStart}
            onCustomEnd={setCustomEnd}
            onApplyCustom={() => loadCategoryTransactions("custom", 0)}
            onNext={() => loadCategoryTransactions(categoryFilter, categoryPage + 1)}
            onPrevious={() => loadCategoryTransactions(categoryFilter, Math.max(0, categoryPage - 1))}
            onEdit={(item) => openEditExpense(item)}
            onDelete={(item) => deleteExpense(item.id, item.kind)}
          />
        )}

      </main>

      {/* =====================================================
          EXPENSE MODAL
      ===================================================== */}

      {showExpenseModal && (
        <Modal
          title={
            editingExpense
              ? (transactionKind === "income" ? "Change Money Received" : "Change Spending")
              : (transactionKind === "income" ? "Add Money Received" : "Add Spending")
          }
          onClose={closeExpenseModal}
        >
          <form
            className="modal-form"
            onSubmit={saveExpense}
          >

            <label>
              Amount in rupees
              <input
                type="number"
                min="0.01"
                step="0.01"
                value={expenseForm.amount}
                onChange={(event) =>
                  setExpenseForm({
                    ...expenseForm,
                    amount: event.target.value,
                  })
                }
                placeholder="For example, 250"
                autoFocus
              />
            </label>

            <label>
              What was it for?
              <select
              value={expenseForm.category_id}
                onChange={(event) =>
                  setExpenseForm({
                    ...expenseForm,
                    category_id: event.target.value,
                  })
                }
              >
                {(transactionKind === "income" ? incomeCategories : expenseCategories).filter((category) => category.is_active).map((category) => (
                  <option
                    key={category.id}
                    value={category.id}
                  >
                    {category.name}
                  </option>
                ))}
              </select>
            </label>

            <label>
              {transactionKind === "income" ? "Day you received it" : "Day you spent it"}
              <input
                type="date"
                value={expenseForm.date}
                onChange={(event) =>
                  setExpenseForm({
                    ...expenseForm,
                    date: event.target.value,
                  })
                }
              />
            </label>

            <label>
              Short note
              <input
                type="text"
                value={expenseForm.description}
                onChange={(event) =>
                  setExpenseForm({
                    ...expenseForm,
                    description: event.target.value,
                  })
                }
                placeholder="For example, lunch"
              />
            </label>

            <div className="modal-actions">

              <button
                type="button"
                className="secondary-button"
                onClick={closeExpenseModal}
              >
                Cancel
              </button>

              <button
                type="submit"
                className="primary-button"
              >
                {transactionBusy ? "Saving…" : editingExpense ? "Save Change" : transactionKind === "income" ? "Save Income" : "Save Spending"}
              </button>

            </div>

          </form>
        </Modal>
      )}

      {/* =====================================================
          BUDGET MODAL
      ===================================================== */}

      {showBudgetModal && (
        <Modal
          title="Choose a Spending Limit"
          onClose={() => setShowBudgetModal(false)}
        >
          <form
            className="modal-form"
            onSubmit={saveBudget}
          >

            <p className="modal-description">
              Pick the most you want to spend this month.
            </p>

            <label>
              Spending limit in rupees
              <input
                type="number"
                min="1"
                step="1"
                value={budgetValue}
                onChange={(event) =>
                  setBudgetValue(event.target.value)
                }
                autoFocus
              />
            </label>

            <div className="modal-actions">

              <button
                type="button"
                className="secondary-button"
                onClick={() =>
                  setShowBudgetModal(false)
                }
              >
                Cancel
              </button>

              <button
                type="submit"
                className="primary-button"
                disabled={financialSettingsSaving}
              >
                {financialSettingsSaving ? "Saving…" : "Save Limit"}
              </button>

            </div>

          </form>
        </Modal>
      )}

      {/* =====================================================
          GOAL MODAL
      ===================================================== */}

      {showGoalModal && (
        <Modal
          title="Update Your Savings Goal"
          onClose={() => setShowGoalModal(false)}
        >
          <form
            className="modal-form"
            onSubmit={saveGoal}
          >

            <label>
              What are you saving for?
              <input
                type="text"
                value={goalForm.name}
                onChange={(event) =>
                  setGoalForm({
                    ...goalForm,
                    name: event.target.value,
                  })
                }
              />
            </label>

            <label>
              How much do you want to save?
              <input
                type="number"
                min="1"
                value={goalForm.target}
                onChange={(event) =>
                  setGoalForm({
                    ...goalForm,
                    target: event.target.value,
                  })
                }
              />
            </label>

            <label>
              How much have you saved so far?
              <input
                type="number"
                min="0"
                value={goalForm.saved}
                onChange={(event) =>
                  setGoalForm({
                    ...goalForm,
                    saved: event.target.value,
                  })
                }
              />
            </label>

            <div className="modal-actions">

              <button
                type="button"
                className="secondary-button"
                onClick={() =>
                  setShowGoalModal(false)
                }
              >
                Cancel
              </button>

              <button
                type="submit"
                className="primary-button"
                disabled={financialSettingsSaving}
              >
                {financialSettingsSaving ? "Saving…" : "Save Goal"}
              </button>

            </div>

          </form>
        </Modal>
      )}

      {showCategoryModal && (
        <Modal title={editingCategory ? "Edit money group" : "Add a money group"} onClose={() => { setShowCategoryModal(false); setEditingCategory(null); }}>
          <form className="modal-form" onSubmit={saveCategory}>
            <p className="settings-note">Give this group a short name, such as Pets or Rent.</p>
            <label>Group name<input autoFocus maxLength={80} value={categoryForm.name} onChange={(event) => setCategoryForm({ ...categoryForm, name: event.target.value })} placeholder="For example, Pets" /></label>
            {!editingCategory && <label>What is this group for?<select value={categoryForm.kind} onChange={(event) => setCategoryForm({ ...categoryForm, kind: event.target.value })}><option value="expense">Money spent</option><option value="income">Money received</option></select></label>}
            {editingCategory && <label>Description<input maxLength={240} value={categoryForm.description || ""} onChange={(event) => setCategoryForm({ ...categoryForm, description: event.target.value })} placeholder="Optional short description" /></label>}
            <div className="modal-actions"><button className="secondary-button" type="button" onClick={() => { setShowCategoryModal(false); setEditingCategory(null); }}>Cancel</button><button className="primary-button" type="submit" disabled={categorySaving}>{categorySaving ? "Saving…" : editingCategory ? "Save changes" : "Add group"}</button></div>
          </form>
        </Modal>
      )}

    </div>
  );
}

/* =========================================================
   NAV ITEM
========================================================= */

function NavItem({
  icon,
  label,
  active,
  onClick,
  badge,
  testId,
}) {
  return (
    <button
      className={`nav-item ${
        active ? "active" : ""
      }`}
      onClick={onClick}
      data-testid={testId}
    >
      <span className="nav-icon">
        {icon}
      </span>

      <span className="nav-label">{label}</span>
      {badge && <span className="nav-badge">{badge}</span>}
    </button>
  );
}

function AuthScreen({ mode, form, message, busy, onChange, onSubmit, onModeChange, showMfaCode, recoveryForm, setRecoveryForm, _recoveryToken, _recoveryStep, onRecoverySubmit, onBackToLogin }) {
  const isRecovery = ["verify", "reset", "email_change"].includes(mode);

  if (isRecovery) {
    return (
      <div className="auth-screen">
        <form className="auth-card" onSubmit={onRecoverySubmit}>
          <div className="brand-icon auth-mark"><Sparkles size={20} /></div>
          <h1>SmartSpend AI</h1>
          {mode === "verify" && (
            <>
              <p>Verify your email address to complete registration.</p>
              <button className="primary-button" type="submit" disabled={busy}>{busy ? "Verifying…" : "Verify email"}</button>
            </>
          )}
          {mode === "reset" && (
            <>
              <p>Enter your new password.</p>
              <label>New password<input required type="password" autoComplete="new-password" value={recoveryForm.password} onChange={(event) => setRecoveryForm({ ...recoveryForm, password: event.target.value })} minLength="12" maxLength="72" /></label>
              <label>Confirm new password<input required type="password" autoComplete="new-password" value={recoveryForm.confirmPassword} onChange={(event) => setRecoveryForm({ ...recoveryForm, confirmPassword: event.target.value })} /></label>
              {message && <div className="auth-message" role="alert">{message}</div>}
              <button className="primary-button" type="submit" disabled={busy}>{busy ? "Resetting…" : "Reset password"}</button>
            </>
          )}
          {mode === "email_change" && (
            <>
              <p>Confirm your new email address.</p>
              <button className="primary-button" type="submit" disabled={busy}>{busy ? "Confirming…" : "Confirm email change"}</button>
            </>
          )}
          <button className="auth-switch" type="button" onClick={onBackToLogin}>
            Back to sign in
          </button>
        </form>
      </div>
    );
  }

  return (
    <div className="auth-screen">
      <form className="auth-card" onSubmit={onSubmit}>
        <div className="brand-icon auth-mark"><Sparkles size={20} /></div>
        <h1>SmartSpend AI</h1>
        <p>Sign in to see your saved spending and income.</p>
        {mode === "register" && (
          <>
            <p className="signup-privacy-notice">Privacy notice before signup: By creating an account, you agree to our <a href="/privacy.html" target="_blank" rel="noopener noreferrer">Privacy Policy</a>.</p>
            <label>Your name<input required autoComplete="name" value={form.name} onChange={(event) => onChange({ ...form, name: event.target.value })} /></label>
            <label className="privacy-toggle"><input type="checkbox" required checked={form.privacyAgreed || false} onChange={(event) => onChange({ ...form, privacyAgreed: event.target.checked })} /><span>I agree to the Privacy Policy</span></label>
          </>
        )}
        <label>Email<input required type="email" autoComplete="email" value={form.email} onChange={(event) => onChange({ ...form, email: event.target.value })} /></label>
        <label>Password<input required type="password" autoComplete={mode === "login" ? "current-password" : "new-password"} value={form.password} onChange={(event) => onChange({ ...form, password: event.target.value })} /></label>
        {mode === "login" && showMfaCode && (
          <label>Authenticator code<input inputMode="numeric" autoComplete="one-time-code" value={form.mfaCode || ""} onChange={(event) => onChange({ ...form, mfaCode: event.target.value })} placeholder="6-digit code" /></label>
        )}
        {mode === "login" && (
          <button className="auth-switch" type="button" onClick={() => {
            setRecoveryForm({ email: "", password: "", confirmPassword: "" });
            setRecoveryStep("request");
            onModeChange("reset");
          }}>
            Forgot password?
          </button>
        )}
        {message && <div className="auth-message" role="alert">{message}</div>}
        <button className="primary-button" type="submit" disabled={busy}>{busy ? "Please wait…" : mode === "login" ? "Sign in" : "Create account"}</button>
        <button className="auth-switch" type="button" onClick={() => onModeChange(mode === "login" ? "register" : "login")}>
          {mode === "login" ? "New here? Create an account" : "Already have an account? Sign in"}
        </button>
      </form>
    </div>
  );
}

/* =========================================================
   DASHBOARD PAGE
========================================================= */

function DashboardPage({
  userName,
  totalBalance,
  monthlyIncome,
  totalSpent,
  savings,
  savingsRate,
  expenses,
  categoryTotals,
  highestCategory,
  savingsGoal,
  onAddExpense,
  onEditExpense,
  onDeleteExpense,
  onEditGoal,
  onOpenCategory,
  expenseCategories,
  usingSavedIncomeSetting,
}) {
  const transactionCount = expenses.length;
  const currentMonthLabel = React.useMemo(() => {
    const { baseMonth, baseYear } = _baseTimeSnapshot;
    return new Date(baseYear, baseMonth, 1).toLocaleString("en-IN", { month: "long", year: "numeric" });
  }, []);

  return (
    <div className="page">

      <div className="dashboard-intro">
        <div>
          <span className="dashboard-eyebrow">YOUR FINANCIAL OVERVIEW</span>
          <h2>Good afternoon, {userName || "there"} <span aria-hidden="true">✦</span></h2>
          <p>A clear view of your money this month.</p>
        </div>
        <div className="period-chip"><Calendar size={15} /> {currentMonthLabel}</div>
      </div>

      {/* STATS */}

      <section className="stats-grid">

        <StatCard
          icon={<Wallet size={20} />}
          title="Money After Spending"
          value={formatMoney(totalBalance)}
          subtitle="Your monthly income minus this month's spending"
          variant="indigo"
          trend="This month"
          trendType="neutral"
        />

        <StatCard
          icon={<TrendingUp size={20} />}
          title="Money Coming In"
          value={formatMoney(monthlyIncome)}
          subtitle={usingSavedIncomeSetting ? "Your saved monthly income amount" : "Money you added this month"}
          variant="emerald"
          trend="Entered by you"
          trendType="neutral"
        />

        <StatCard
          icon={<CreditCard size={20} />}
          title="Money Spent"
          value={formatMoney(totalSpent)}
          subtitle={`${transactionCount} time${transactionCount === 1 ? "" : "s"} you spent money`}
          variant="rose"
          trend="This month"
          trendType="neutral"
        />

        <StatCard
          icon={<PiggyBank size={20} />}
          title="Money Left to Save"
          value={formatMoney(savings)}
          subtitle={`${savingsRate.toFixed(1)}% of your income is left after spending`}
          variant="violet"
          trend="After spending"
          trendType="neutral"
        />

      </section>

      <SpendingTrend expenses={expenses} totalSpent={totalSpent} />

      {/* MAIN GRID */}

      <section className="dashboard-grid">

        <div className="card recent-expenses-card">

          <div className="card-header">

            <div>
              <h2>Latest Spending</h2>
              <p>The money you entered most recently</p>
            </div>

            <button
              className="primary-button"
              onClick={onAddExpense}
            >
              <Plus size={15} style={{ display: "inline-block", verticalAlign: "middle", marginRight: "4px" }} />
              Add Spending
            </button>

          </div>

          <ExpenseList
            expenses={expenses}
            onEdit={onEditExpense}
            onDelete={onDeleteExpense}
            onAdd={onAddExpense}
          />

        </div>

        <SpendingOverview
          categoryTotals={categoryTotals}
          totalSpent={totalSpent}
          categories={expenseCategories}
          onOpenCategory={onOpenCategory}
        />

      </section>

      {/* AI INSIGHT */}

      <div className="card ai-banner">

        <div className="ai-banner-icon">
          <Sparkles size={22} />
        </div>

        <div className="ai-banner-content">
          <div className="ai-banner-badge">A QUICK TIP</div>
          <h3>A simple spending tip</h3>

          <p>
            {totalSpent === 0
              ? "Add your first spending item to get a tip based on your own activity."
              : <>You spent the most on <strong>{highestCategory.category}</strong> ({formatMoney(highestCategory.amount)}). A spending limit can help you keep track.</>}
          </p>
        </div>

      </div>

      {/* SAVINGS GOAL */}

      <SavingsGoalCard
        savingsGoal={savingsGoal}
        onEdit={onEditGoal}
      />

    </div>
  );
}

function SpendingTrend({ expenses, totalSpent }) {
  const weeks = useMemo(() => {
    const buckets = [0, 0, 0, 0, 0];
    expenses.forEach((expense) => {
      const day = new Date(expense.date).getDate();
      const index = Math.min(Math.floor((day - 1) / 7), 4);
      if (index >= 0) buckets[index] += Number(expense.amount || 0);
    });
    return buckets;
  }, [expenses]);
  const max = Math.max(...weeks, 1);
  const labels = ["Week 1", "Week 2", "Week 3", "Week 4", "Week 5"];

  return (
    <section className="trend-panel card">
      <div className="trend-panel-heading">
        <div>
          <span className="dashboard-eyebrow">CASH FLOW</span>
          <h3>Spending this month</h3>
          <p className="trend-explanation">Each bar shows how much you spent that week.</p>
        </div>
        <div className="trend-total">{formatMoney(totalSpent)} <span>total spent</span></div>
      </div>
      <div className="trend-chart" role="img" aria-label="Weekly spending chart for this month">
        <div className="trend-gridlines"><i /><i /><i /><i /></div>
        {weeks.map((amount, index) => (
          <div className="trend-column" key={labels[index]}>
            <span className="trend-column-value">{amount ? formatMoney(amount) : "—"}</span>
            <div className="trend-bar-track"><div className={`trend-bar ${index === weeks.indexOf(max) && amount > 0 ? "highlight" : ""}`} style={{ height: `${amount ? Math.max((amount / max) * 100, 7) : 0}%` }} /></div>
            <span className="trend-column-label">{labels[index]}</span>
          </div>
        ))}
      </div>
    </section>
  );
}

/* =========================================================
   STAT CARD
========================================================= */

function StatCard({
  icon,
  title,
  value,
  subtitle,
  variant = "indigo",
  trend,
  trendType = "neutral",
}) {
  return (
    <div className={`stat-card stat-card-${variant}`}>

      <div className="stat-top">
        <span className="stat-title">{title}</span>
        <div className={`stat-icon stat-icon-${variant}`}>
          {icon}
        </div>
      </div>

      <div className="stat-value">
        {value}
      </div>

      <div className="stat-bottom">
        {trend && (
          <span className={`trend-pill trend-${trendType}`}>
            {trendType === "up" ? "↑" : trendType === "down" ? "↓" : "•"} {trend}
          </span>
        )}
        <span className="stat-subtitle">
          {subtitle}
        </span>
      </div>

    </div>
  );
}

/* =========================================================
   EXPENSE LIST
========================================================= */

function ExpenseList({
  expenses,
  onEdit,
  onDelete,
  onAdd,
}) {
  if (!expenses.length) {
    return (
      <div className="empty-state">
        <div className="empty-icon">
          <Receipt size={36} />
        </div>

        <h3>Nothing added yet</h3>

        <p>
          Get started: 1) add money you received, 2) add something you spent, 3) look at your charts and tips.
        </p>
        <p>To add spending, enter the amount, choose what it was for, and save.</p>
        {onAdd && <button className="primary-button" onClick={onAdd}>Add your first spending</button>}
      </div>
    );
  }

  return (
    <div className="expense-list">

      {expenses.map((expense) => (
        <div
          className="expense-row"
          key={expense.id}
        >

          <div className="expense-left">

            <div
              className={`expense-icon ${expense.category
                .toLowerCase()
                .replace(/\s+/g, "-")}`}
            >
              {CATEGORY_ICONS[expense.category] || <Coins size={17} />}
            </div>

            <div className="expense-info">

              <strong>
                {expense.description}
              </strong>

              <span className={`category-tag tag-${expense.category.toLowerCase().replace(/\s+/g, "-")}`}>
                {expense.category}
              </span>

            </div>

          </div>

          <div className="expense-right">

            <strong className="expense-amount">
              -{formatMoney(expense.amount)}
            </strong>

            <button
              className="icon-button edit"
              title="Edit"
              onClick={() => onEdit(expense)}
            >
              <Pencil size={14} />
            </button>

            <button
              className="icon-button delete"
              title="Delete"
              onClick={() => onDelete(expense.id)}
            >
              <Trash2 size={14} />
            </button>

          </div>

        </div>
      ))}

    </div>
  );
}

/* =========================================================
   SPENDING OVERVIEW
========================================================= */

function SpendingOverview({
  categoryTotals,
  totalSpent,
  categories,
  onOpenCategory,
}) {
  const categoryColors = {
    Food: "#f43f5e",
    Travel: "#06b6d4",
    Shopping: "#8b5cf6",
    Bills: "#f59e0b",
    Entertainment: "#10b981",
    "Other Expenses": "#64748b",
  };
  const names = categories.map((category) => category.name);

  const categoryPercentages = {};

    names.forEach((category) => {
    categoryPercentages[category] =
      totalSpent > 0
        ? (categoryTotals[category] / totalSpent) * 100
        : 0;
  });

  const gradient = (() => {
    if (!totalSpent || totalSpent <= 0) return "#e2e8f0";
    let currentPct = 0;
    const stops = [];
    names.forEach((cat, index) => {
      const pct = ((categoryTotals[cat] || 0) / totalSpent) * 100;
      if (pct > 0) {
        const nextPct = currentPct + pct;
        stops.push(`${categoryColors[cat] || `hsl(${index * 37 % 360} 68% 56%)`} ${currentPct.toFixed(1)}% ${nextPct.toFixed(1)}%`);
        currentPct = nextPct;
      }
    });
    return stops.length > 0 ? `conic-gradient(${stops.join(", ")})` : "#e2e8f0";
  })();

  return (
    <div className="card spending-card">

      <div className="card-header simple">
        <div>
          <h2>Where Your Money Went</h2>
          <p>Each part shows where this month's money went</p>
        </div>
      </div>

      <div className="donut-wrapper">

        <div
          className="donut"
          style={{
            background: gradient,
          }}
        >
          <div className="donut-inner">

            <strong>
              {formatMoney(totalSpent)}
            </strong>

            <span>Spent this month</span>

          </div>
        </div>

      </div>

      <div className="category-legend">

        {categories.map((category, index) => (
          <button className="legend-row category-legend-button" type="button" key={category.id} onClick={() => onOpenCategory(category)} title={`Open ${category.name} details`} aria-label={`Open ${category.name} details`}>

            <div className="legend-name">

              <span
                className={`legend-dot ${category.name
                  .toLowerCase()
                .replace(/\s+/g, "-")}`}
                style={{ background: categoryColors[category.name] || `hsl(${index * 37 % 360} 68% 56%)` }}
              />

              {category.name}

            </div>

            <strong>{formatMoney(categoryTotals[category.name] || 0)} · {(categoryPercentages[category.name] || 0).toFixed(1)}%</strong>

          </button>
        ))}

      </div>

    </div>
  );
}

/* =========================================================
   SAVINGS GOAL CARD
========================================================= */

function SavingsGoalCard({
  savingsGoal,
  onEdit,
}) {
  const percentage =
    savingsGoal.target > 0
      ? Math.min(
          (savingsGoal.saved /
            savingsGoal.target) *
            100,
          100
        )
      : 0;

  const remaining = Math.max(
    savingsGoal.target -
      savingsGoal.saved,
    0
  );

  return (
    <div className="card savings-goal-card">

      <div className="card-header">

        <div>
          <h2 className="title-with-icon">
            <Trophy size={20} className="title-icon trophy-color" />
            <span>{savingsGoal.name}</span>
          </h2>

          <p>
            {savingsGoal.target > 0 ? "See how much you have saved so far." : "Choose something to save for to get started."}
          </p>
        </div>

        <button
          className="secondary-button"
          onClick={onEdit}
        >
          {savingsGoal.target > 0 ? "Change Goal" : "Set a Goal"}
        </button>

      </div>

      <div className="goal-progress">

        <div
          className="progress-track"
        >
          <div
            className="progress-fill"
            style={{
              width: `${percentage}%`,
            }}
          />
        </div>

        <div className="goal-stats">

          <span>
            {formatMoney(savingsGoal.saved)} saved
          </span>

          <strong className="goal-pct-badge">
            {percentage.toFixed(0)}%
          </strong>

          <span>
            {formatMoney(remaining)} remaining
          </span>

        </div>

      </div>

    </div>
  );
}

/* =========================================================
   EXPENSES PAGE
========================================================= */

function ExpensesPage({
  expenses,
  onAddExpense,
  onEditExpense,
  onDeleteExpense,
  incomeTransactions,
  expenseCategories,
  incomeCategories,
  onOpenCategory,
  onAddIncome,
  onAddCategory,
}) {
  const total = sumAmounts(expenses);
  const [searchQuery, setSearchQuery] = useState("");
  const trimmedQuery = searchQuery.trim().toLowerCase();
  const visibleExpenses = trimmedQuery
    ? expenses.filter((item) => `${item.description || ""} ${item.category || ""}`.toLowerCase().includes(trimmedQuery))
    : expenses;

  return (
    <div className="page">

      <div className="page-heading">

        <div>
          <h2>My Spending</h2>

          <p>
            Add, change, or remove the money you have spent.
          </p>
        </div>

        <button
          className="primary-button"
          onClick={onAddExpense}
        >
          + Add Spending
        </button>

      </div>

      <div className="summary-strip">

        <div>
          <span>Times You Spent</span>
          <strong>{expenses.length}</strong>
        </div>

        <div>
          <span>Money Spent</span>
          <strong>{formatMoney(total)}</strong>
        </div>

      </div>

      <label>Search spending<input data-testid="expenses-search" value={searchQuery} onChange={(event) => setSearchQuery(event.target.value)} placeholder="Search by note or group" /></label>

      <div className="card full-card">

        {trimmedQuery && visibleExpenses.length === 0 ? (
          <p className="category-empty">No spending matches your search.</p>
        ) : (
          <ExpenseList
            expenses={visibleExpenses}
            onEdit={onEditExpense}
            onDelete={onDeleteExpense}
            onAdd={onAddExpense}
          />
        )}

      </div>

      <div className="category-groups">
        <section className="card category-group-card">
          <div className="card-header"><div><h2>Spending groups</h2><p>Choose a group to see its money and entries.</p></div><button type="button" className="secondary-button" onClick={() => onAddCategory("expense")}><Plus size={14} /> Add group</button></div>
          <div className="category-tile-grid">
            {expenseCategories.map((category, index) => {
              const total = sumAmounts(expenses.filter((item) => item.category_id === category.id));
              return <button className="category-tile" type="button" key={category.id} onClick={() => onOpenCategory(category)}>
                <span className="category-tile-icon" style={{ "--category-color": `hsl(${index * 37 % 360} 58% 48%)` }}>{CATEGORY_ICONS[category.name] || <Package size={17} />}</span>
                <span><strong>{category.name}</strong><small>{category.description || "See entries in this group"}</small></span>
                <b>{formatMoney(total)}</b>
              </button>;
            })}
          </div>
        </section>
        <section className="card category-group-card">
          <div className="card-header"><div><h2>Money received</h2><p>Choose a group to see income you added.</p></div><div className="button-group"><button type="button" className="secondary-button" onClick={() => onAddCategory("income")}><Plus size={14} /> Add group</button><button type="button" className="secondary-button" onClick={onAddIncome}><Plus size={14} /> Add income</button></div></div>
          <div className="category-tile-grid">
            {incomeCategories.map((category, index) => {
              const total = sumAmounts(incomeTransactions.filter((item) => item.category_id === category.id));
              return <button className="category-tile" type="button" key={category.id} onClick={() => onOpenCategory(category)}>
                <span className="category-tile-icon income" style={{ "--category-color": `hsl(${index * 49 + 120} 52% 42%)` }}>{INCOME_ICONS[category.name] || <Banknote size={17} />}</span>
                <span><strong>{category.name}</strong><small>{category.description || "See entries in this group"}</small></span>
                <b>{formatMoney(total)}</b>
              </button>;
            })}
          </div>
        </section>
      </div>

    </div>
  );
}

function CategoryDetail({ category, summary, transactions, totalCount, period, search, page, busy, customStart, customEnd, onClose, onPeriodChange, onSearchChange, onCustomStart, onCustomEnd, onApplyCustom, onNext, onPrevious, onEdit, onDelete }) {
  const icon = category.kind === "income" ? (INCOME_ICONS[category.name] || <HandCoins size={17} />) : (CATEGORY_ICONS[category.name] || <Package size={17} />);
  const max = Math.max(Number(summary?.current_month || 0), Number(summary?.previous_month || 0), 1);
  return <div className="category-detail-overlay" role="dialog" aria-modal="true" aria-label={`${category.name} details`} onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
    <section className="category-detail-card">
      <header className="category-detail-header">
        <div className="category-detail-title"><span className="category-tile-icon">{icon}</span><div><h2>{category.name} {category.kind === "income" ? "Income" : "Spending"}</h2><p>{category.description || (category.kind === "income" ? "Money you received in this group." : "Money you spent in this group.")}</p></div></div>
        <button className="modal-close" type="button" onClick={onClose} aria-label="Close category details"><X size={18} /></button>
      </header>
      <p className="category-simple-explanation">{category.kind === "income" ? `This is all the money you received as ${category.name.toLowerCase()}.` : `This is all the money you spent on ${category.name.toLowerCase()}.`}</p>
      {busy && <div className="category-loading">Loading saved entries…</div>}
      <div className="category-summary-grid">
        <div><span>Total {category.kind === "income" ? "received" : "spent"}</span><strong>{formatMoney(summary?.total)}</strong></div>
        <div><span>This month</span><strong>{formatMoney(summary?.current_month)}</strong></div>
        <div><span>Last month</span><strong>{formatMoney(summary?.previous_month)}</strong></div>
        <div><span>Entries</span><strong>{summary?.transaction_count || 0}</strong></div>
      </div>
      <section className="category-chart-block">
        <div className="category-chart-heading"><h3>{category.kind === "income" ? "Money received" : "Money spent"}</h3><p>Compare this month with last month.</p></div>
        <div className="category-comparison-chart" role="img" aria-label="Bar chart comparing this month and last month">
          {[{ label: "Last month", amount: Number(summary?.previous_month || 0) }, { label: "This month", amount: Number(summary?.current_month || 0) }].map((bar) => <div className="category-chart-bar-wrap" key={bar.label}><strong>{formatMoney(bar.amount)}</strong><div className="category-chart-bar-track"><div className={`category-chart-bar ${bar.label === "This month" ? "current" : ""}`} style={{ height: `${bar.amount ? Math.max(bar.amount / max * 100, 5) : 0}%` }} /></div><small>{bar.label}</small></div>)}
        </div>
      </section>
      <div className="category-transactions-heading"><div><h3>Entries in this group</h3><p>Each row shows the date, note, and amount.</p></div><input aria-label="Search entries" placeholder="Search notes…" value={search} onChange={(event) => onSearchChange(event.target.value)} /></div>
      <div className="category-filters" aria-label="Filter by date">
        {["all", "today", "week", "month", "last_month", "custom"].map((value) => <button type="button" key={value} className={period === value ? "selected" : ""} onClick={() => onPeriodChange(value)}>{({ all: "All time", today: "Today", week: "This week", month: "This month", last_month: "Last month", custom: "Choose dates" })[value]}</button>)}
        {period === "custom" && <><label>From<input type="date" value={customStart} onChange={(event) => onCustomStart(event.target.value)} /></label><label>To<input type="date" value={customEnd} onChange={(event) => onCustomEnd(event.target.value)} /></label><button type="button" onClick={onApplyCustom}>Apply dates</button></>}
      </div>
      <div className="category-filter-summary"><span>Money in these dates</span><strong>{formatMoney(summary?.filtered_total)}</strong><small>{summary?.filtered_count || 0} entr{summary?.filtered_count === 1 ? "y" : "ies"}</small></div>
      <div className="category-transaction-list">
        {!transactions.length && !busy ? <p className="category-empty">No entries match these dates yet.</p> : transactions.map((item) => <div className="category-transaction-row" key={`${item.kind}-${item.id}`}><span className="category-transaction-date">{item.transaction_date ? new Date(`${item.transaction_date}T12:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "Date not saved"}</span><span className="category-transaction-description"><strong>{item.description || "No note"}</strong>{item.notes && <small>{item.notes}</small>}</span><strong className={item.kind === "income" ? "income-amount" : "expense-amount"}>{item.kind === "income" ? "+" : "−"}{formatMoney(item.amount)}</strong><button className="icon-button edit" type="button" title="Edit entry" onClick={() => onEdit(item)}><Pencil size={14} /></button><button className="icon-button delete" type="button" title="Delete entry" onClick={() => onDelete(item)}><Trash2 size={14} /></button></div>)}
      </div>
      <footer className="category-pagination"><span>{totalCount} entr{totalCount === 1 ? "y" : "ies"} · Page {page + 1}</span><div><button type="button" className="secondary-button" disabled={page === 0 || busy} onClick={onPrevious}>Previous</button><button type="button" className="secondary-button" disabled={(page + 1) * 20 >= totalCount || busy} onClick={onNext}>Next</button></div></footer>
    </section>
  </div>;
}

/* =========================================================
   ANALYTICS PAGE
========================================================= */

function AnalyticsPage({ expenses }) {
  const { baseMonth, baseYear } = _baseTimeSnapshot;
  const months = React.useMemo(() => {
    return Array.from({ length: 8 }, (_, index) => {
      const date = new Date(baseYear, baseMonth - 7 + index, 1);
      return { key: getMonthKey(date), label: date.toLocaleString("en-IN", { month: "short" }), fullLabel: date.toLocaleString("en-IN", { month: "short", year: "numeric" }) };
    });
  }, [baseMonth, baseYear]);

  const categories = useMemo(() => [...new Set([...CATEGORIES, ...expenses.map((expense) => expense.category).filter(Boolean)])], [expenses]);

  const monthlyData = useMemo(() => {
    return months.map((month) => {
      const row = { ...month, total: 0 };

      categories.forEach((category) => {
        row[category] = 0;
      });

      expenses.forEach((expense) => {
        if (getMonthKey(expense.date) !== month.key) return;

        const category = expense.category || "Other Expenses";
        const amount = Number(expense.amount || 0);

                row[category] = Math.round((row[category] + amount) * 100) / 100;
        row.total += amount;
      });

      return row;
    });
  }, [expenses, months, categories]);

  const categoryTotals = useMemo(() => {
    const totals = Object.fromEntries(
      categories.map((category) => [category, 0])
    );

    monthlyData.forEach((month) => {
      categories.forEach((category) => {
        totals[category] += month[category];
      });
    });

    return totals;
  }, [monthlyData, categories]);

  const totalSpending = monthlyData.reduce(
    (sum, month) => sum + month.total,
    0
  );

  const activeMonths = monthlyData.filter(
    (month) => month.total > 0
  ).length;

  const transactionCount = expenses.filter((expense) =>
    monthlyData.some(
      (month) => getMonthKey(expense.date) === month.key
    )
  ).length;

  const monthlyAverage =
    activeMonths > 0 ? totalSpending / activeMonths : 0;

  const maxMonthlySpending = Math.max(
    ...monthlyData.map((month) => month.total),
    1
  );

  const topCategory = [...categories].sort(
    (a, b) => categoryTotals[b] - categoryTotals[a]
  )[0];

  return (
    <div className="page analytics-page">

      {/* HEADER */}
      <section className="analytics-title-section">
        <div>
          <div className="analytics-kicker">
            YOUR SPENDING, MADE CLEAR
          </div>
          <h2 className="title-with-icon">
            <LineChart size={22} className="title-icon" />
            <span>Charts & Totals</span>
          </h2>
            <p>See how your spending changed over the last eight months.</p>
        </div>

        <div className="analytics-period">
          <span>Months Shown</span>
          <strong>{months[0].fullLabel} – {months[months.length - 1].fullLabel}</strong>
        </div>
      </section>

      {/* SUMMARY */}
      <section className="analytics-summary-cards">
        <div className="analytics-summary-card">
          <span>Money Spent</span>
          <strong>{formatMoney(totalSpending)}</strong>
          <small>{months[0].fullLabel} – {months[months.length - 1].fullLabel}</small>
        </div>

        <div className="analytics-summary-card">
          <span>Usual Monthly Spending</span>
          <strong>{formatMoney(monthlyAverage)}</strong>
          <small>
            Based on {activeMonths} month{activeMonths === 1 ? "" : "s"} with spending
          </small>
        </div>

        <div className="analytics-summary-card">
          <span>Times You Spent</span>
          <strong>{transactionCount}</strong>
            <small>{months[0].fullLabel} – {months[months.length - 1].fullLabel}</small>
        </div>
      </section>

      {/* MONTHLY CHART */}
      <section className="analytics-panel">
        <div className="analytics-panel-header">
          <div>
            <div className="analytics-kicker">
              SPENDING EACH MONTH
            </div>
            <h3>How Much You Spent Each Month</h3>
            <p>
              Each bar is one month. Taller bars mean you spent more that month.
            </p>
          </div>

          <div className="chart-legend">
            <span>
              <i className="legend-square" />
              Money Spent
            </span>
          </div>
        </div>

        <div className="analytics-chart">
          <div className="chart-y-axis">
            <span>{formatMoney(maxMonthlySpending)}</span>
            <span>{formatMoney(maxMonthlySpending * 0.75)}</span>
            <span>{formatMoney(maxMonthlySpending * 0.5)}</span>
            <span>{formatMoney(maxMonthlySpending * 0.25)}</span>
            <span>₹0</span>
          </div>

          <div className="chart-area">
            <div className="chart-grid-lines">
              <span />
              <span />
              <span />
              <span />
              <span />
            </div>

            <div className="chart-columns">
              {monthlyData.map((month) => {
                const height =
                  month.total > 0
                    ? Math.max(
                        (month.total / maxMonthlySpending) * 100,
                        3
                      )
                    : 0;

                return (
                  <div
                    className="analytics-chart-column"
                    key={month.key}
                    title={`${month.fullLabel}: ${formatMoney(month.total)}`}
                  >
                    <div className="chart-value">
                      {formatMoney(month.total)}
                    </div>

                    <div className="chart-bar-container">
                      <div
                        className={`analytics-chart-bar ${
                          month.total === 0 ? "zero" : ""
                        }`}
                        style={{ height: `${height}%` }}
                      />
                    </div>

                    <strong>{month.label}</strong>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      </section>

      {/* CATEGORY BREAKDOWN */}
      <section className="analytics-panel">
        <div className="analytics-panel-header">
          <div>
            <div className="analytics-kicker">
              WHAT YOU SPENT IT ON
            </div>
            <h3>Spending by Type</h3>
            <p>
              See how much went to food, travel, shopping, bills, fun, and other things.
            </p>
          </div>
        </div>

        <div className="category-breakdown-list">
          {categories.map((category) => {
            const amount = categoryTotals[category] || 0;
            const percentage =
              totalSpending > 0
                ? (amount / totalSpending) * 100
                : 0;

            return (
              <div
                className="category-breakdown-row"
                key={category}
              >
                <div className="category-breakdown-name">
                  <span className="category-breakdown-icon">
                    {CATEGORY_ICONS[category]}
                  </span>
                  <strong>{category}</strong>
                </div>

                <div className="category-breakdown-bar">
                  <div
                    className="category-breakdown-fill"
                    style={{ width: `${percentage}%` }}
                  />
                </div>

                <strong className="category-breakdown-amount">
                  {formatMoney(amount)}
                </strong>

                <span className="category-breakdown-percent">
                  {percentage.toFixed(1)}%
                </span>
              </div>
            );
          })}
        </div>
      </section>

      {/* EXACT MONTHLY TABLE */}
      <section className="analytics-panel">
        <div className="analytics-panel-header">
          <div>
            <div className="analytics-kicker">
              MONTH BY MONTH
            </div>
            <h3>Your Spending by Month and Type</h3>
            <p>
              Each row is a month. Each column shows what you spent it on.
            </p>
          </div>
        </div>

        <div className="analytics-table-wrap">
          <table className="analytics-table">
            <thead>
              <tr>
                <th>Month</th>
                {categories.map((category) => (
                  <th key={category}>{category}</th>
                ))}
                <th className="analytics-table-total">Total</th>
              </tr>
            </thead>

            <tbody>
              {monthlyData.map((month) => (
                <tr key={month.key}>
                  <td className="analytics-month-cell">
                    <strong>{month.label}</strong>
                    <small>{month.key.slice(0, 4)}</small>
                  </td>

                  {categories.map((category) => (
                    <td key={`${month.key}-${category}`}>
                      {formatMoney(month[category])}
                    </td>
                  ))}

                  <td className="analytics-table-total">
                    <strong>{formatMoney(month.total)}</strong>
                  </td>
                </tr>
              ))}

              <tr className="analytics-grand-total">
                <td>
                  <strong>All Months</strong>
                </td>

                {categories.map((category) => (
                  <td key={`grand-${category}`}>
                    <strong>
                      {formatMoney(categoryTotals[category])}
                    </strong>
                  </td>
                ))}

                <td className="analytics-table-total">
                  <strong>{formatMoney(totalSpending)}</strong>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      {/* TOP CATEGORY FOOTER */}
      <div className="analytics-footer-note">
        <span><Sparkles size={16} className="sparkles-icon" /></span>
        <div>
          <strong>You spent the most on:</strong>{" "}
          {categoryTotals[topCategory] > 0
            ? `${topCategory} — ${formatMoney(categoryTotals[topCategory])}`
            : "Nothing added yet"}
        </div>
      </div>

    </div>
  );
}

/* =========================================================
   AI INSIGHTS
========================================================= */

function AIInsightsPage({
  totalSpent,
  monthlyIncome,
  monthlyBudget,
  budgetRemaining,
  highestCategory,
  _categoryTotals,
  savingsRate,
}) {
  const [insights, setInsights] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  useEffect(() => {
    let active = true;
    fetchAIInsights({
      total_spent: totalSpent,
      monthly_income: monthlyIncome,
      monthly_budget: monthlyBudget,
      budget_remaining: budgetRemaining,
      highest_category: highestCategory.category,
      highest_category_amount: highestCategory.amount,
      savings_rate: savingsRate,
    })
      .then((data) => {
        if (active) setInsights(data);
      })
      .catch((err) => {
        if (active) setError(err.message || "Could not load insights.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [totalSpent, monthlyIncome, monthlyBudget, budgetRemaining, highestCategory, savingsRate]);

  if (loading) return <div className="page"><p className="privacy-loading" role="status">Loading your tips…</p></div>;
  if (error) return <div className="page"><div className="privacy-alert error" role="alert">{error}</div></div>;

  const suggestions = insights?.suggestions || [];
  const source = insights?.source || "rules_fallback";

  return (
    <div className="page">

      <div className="page-heading">

        <div>
          <h2 className="title-with-icon">
            <Sparkles size={22} className="title-icon sparkles-icon" />
            <span>Helpful Tips</span>
          </h2>

          <p>
            Friendly tips based on the numbers you entered.
            {source === "gemini" && <span className="ai-source-badge">Powered by Gemini AI</span>}
            {source === "rules_fallback" && <span className="ai-source-badge fallback">Using built-in tips</span>}
          </p>
        </div>

      </div>

      <div className="insight-hero card">

        <div className="big-ai-icon">
          <Sparkles size={28} />
        </div>

        <div>

          <h2>
            Your Money Tips
          </h2>

          <p>
            These simple tips can help you understand your spending this month.
          </p>

        </div>

      </div>

      <div className="insights-grid">

        {suggestions.map((suggestion, index) => (
          <div
            className="insight-card card"
            key={index}
          >

            <div className="insight-number">
              {index + 1}
            </div>

            <p>
              {suggestion}
            </p>

          </div>
        ))}

      </div>

      <div className="card recommendation-card">

        <h2>One Helpful Reminder</h2>

        <div className="recommendation">

          <div className="recommendation-icon">
            <Target size={22} />
          </div>

          <div>

            <strong>
              {monthlyBudget > 0
                ? `Try to keep ${formatMoney(budgetRemaining)} or less for the rest of this month.`
                : "Set a spending limit to see how much you have left to spend."}
            </strong>

            {monthlyBudget > 0 && <p>Money left under your spending limit: {formatMoney(budgetRemaining)}</p>}

          </div>

        </div>

      </div>

    </div>
  );
}

/* =========================================================
   BUDGET PAGE
========================================================= */

function BudgetPage({
  monthlyBudget,
  totalSpent,
  budgetRemaining,
  budgetUsedPercent,
  categoryTotals,
  onEditBudget,
}) {
  return (
    <div className="page">

      <div className="card budget-manager">

        <div className="budget-header">

          <div>

            <h2 className="title-with-icon">
              <Target size={22} className="title-icon" />
              <span>Spending Limit</span>
            </h2>

            <p>
              Choose how much you want to spend this month. We will show how much is left.
            </p>

          </div>

          <button
            className="primary-button"
            onClick={onEditBudget}
          >
            Choose a Spending Limit
          </button>

        </div>

        <div className="budget-main">

          <div
            className="budget-circle"
            style={{
              "--budget-percent": `${budgetUsedPercent}%`,
            }}
          >

            <div className="budget-circle-inner">

              <strong>
                {monthlyBudget > 0 ? `${budgetUsedPercent.toFixed(0)}%` : "—"}
              </strong>

              <span>{monthlyBudget > 0 ? "of your limit used" : "Set a limit to begin"}</span>

            </div>

          </div>

          <div className="budget-numbers">

            <div className="budget-number-card">
              <span>Your spending limit</span>
              <strong>
                {formatMoney(monthlyBudget)}
              </strong>
              <small>The most you plan to spend this month</small>
            </div>

            <div className="budget-number-card">
              <span>Money spent</span>
              <strong>
                {formatMoney(totalSpent)}
              </strong>
              <small>Added expenses this month</small>
            </div>

            <div className="budget-number-card">
              <span>Money left</span>
              <strong>
                {formatMoney(budgetRemaining)}
              </strong>
              <small>What you can still spend</small>
            </div>

            <div className="budget-number-card">
              <span>How it is going</span>
              <strong
                className={
                  budgetUsedPercent >= 100
                    ? "danger-text"
                    : "success-text"
                }
              >
                  {monthlyBudget <= 0
                    ? "Choose a limit"
                    : budgetUsedPercent >= 100
                      ? "Limit reached"
                      : "Within your limit"}
              </strong>
            </div>

          </div>

        </div>

      </div>

      <div className="card category-budget-guide">

        <div className="card-header simple">

          <div>
            <h2>Spending by Type</h2>

            <p>
              Each bar shows how much of your limit went to that type of spending.
            </p>
          </div>

        </div>

        <CategoryBudgetRows
          categoryTotals={categoryTotals}
          monthlyBudget={monthlyBudget}
        />

      </div>

    </div>
  );
}

/* =========================================================
   CATEGORY BUDGET ROWS
========================================================= */

function CategoryBudgetRows({
  categoryTotals,
  monthlyBudget,
}) {
  return (
    <div className="category-budget-list">

      {Object.keys(categoryTotals).map((category) => {

        const amount =
          categoryTotals[category] || 0;

        const percentage =
          monthlyBudget > 0
            ? Math.min(
                (amount / monthlyBudget) * 100,
                100
              )
            : 0;

        return (
          <div
            className="budget-category-row"
            key={category}
          >

            <div className="budget-category-label">

              <strong>
                {category}
              </strong>

              <span>
                {formatMoney(amount)}
              </span>

            </div>

            <div className="budget-category-bar">

              <div
                className="budget-category-fill"
                style={{
                  width: `${percentage}%`,
                }}
              />

            </div>

            <strong className="budget-category-percent">
              {percentage.toFixed(0)}%
            </strong>

          </div>
        );
      })}

    </div>
  );
}

/* =========================================================
   SAVINGS GOALS PAGE
========================================================= */

function SavingsGoalsPage({
  savingsGoal,
  onEditGoal,
}) {
  const percentage =
    savingsGoal.target > 0
      ? Math.min(
          (savingsGoal.saved /
            savingsGoal.target) *
            100,
          100
        )
      : 0;

  return (
    <div className="page">

      <div className="page-heading">

        <div>
          <h2 className="title-with-icon">
            <Trophy size={22} className="title-icon trophy-color" />
            <span>My Savings Goal</span>
          </h2>

          <p>
            Pick something you want to save for and watch your progress grow.
          </p>
        </div>

        <button
          className="primary-button"
          onClick={onEditGoal}
        >
          Change Goal
        </button>

      </div>

      <div className="goal-large card">

        <div className="goal-large-icon">
          <Trophy size={42} />
        </div>

        <h2>{savingsGoal.name}</h2>

        <p>
          {savingsGoal.target > 0
            ? `${formatMoney(savingsGoal.saved)} saved out of ${formatMoney(savingsGoal.target)}`
            : "Choose what you are saving for and how much you need."}
        </p>

        <div className="large-progress">

          <div
            className="large-progress-fill"
            style={{
              width: `${percentage}%`,
            }}
          />
        </div>

        <strong className="goal-large-percent">
          {percentage.toFixed(0)}%
        </strong>
        <p>{savingsGoal.target > 0 ? "This is how much of your goal you have saved." : "Your progress will show here after you set a goal."}</p>

      </div>

    </div>
  );
}

/* =========================================================
   TWO-FACTOR AUTHENTICATION (SETTINGS)
========================================================= */

function MfaSettings({ mfaEnabled, onSessionCleared }) {
  const [enabled, setEnabled] = useState(Boolean(mfaEnabled));
  const [enrollData, setEnrollData] = useState(null);
  const [code, setCode] = useState("");
  const [recoveryCodes, setRecoveryCodes] = useState([]);
  const [disablePassword, setDisablePassword] = useState("");
  const [disableCode, setDisableCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  async function startEnroll() {
    setBusy(true); setError(""); setMessage("");
    try {
      const data = await apiRequest("/auth/mfa/enroll", { method: "POST" });
      setEnrollData(data);
      setCode("");
      setMessage("Add the secret below to your authenticator app, then confirm with a 6-digit code.");
    } catch (enrollError) {
      if ((enrollError.message || "").includes("already enabled")) {
        setEnabled(true);
        setEnrollData(null);
        setMessage("Two-factor authentication is already enabled.");
      } else {
        setError(enrollError.message || "Could not start two-factor setup.");
      }
    } finally { setBusy(false); }
  }

  async function confirmEnroll(event) {
    event.preventDefault();
    setBusy(true); setError(""); setMessage("");
    try {
      const result = await apiRequest("/auth/mfa/confirm", { method: "POST", body: JSON.stringify({ code: code.trim() }) });
      setEnabled(true);
      setEnrollData(null);
      setCode("");
      setRecoveryCodes(result.recovery_codes || []);
      setMessage(result.message || "Two-factor authentication enabled.");
    } catch (confirmError) {
      setError(confirmError.message || "Could not confirm that code.");
    } finally { setBusy(false); }
  }

  async function disableMfa(event) {
    event.preventDefault();
    setBusy(true); setError(""); setMessage("");
    try {
      await apiRequest("/auth/mfa/disable", { method: "POST", body: JSON.stringify({ current_password: disablePassword, code: disableCode.trim() }) });
      onSessionCleared();
    } catch (disableError) {
      setError(disableError.message || "Could not disable two-factor authentication.");
      setBusy(false);
    }
  }

  return (
    <div className="card settings-card">
      <h2>Two-factor authentication</h2>
      <p>Use an authenticator app code (or a recovery code) in addition to your password when signing in.</p>
      {error && <div className="privacy-alert error" role="alert">{error}</div>}
      {message && <div className="privacy-alert success" role="status">{message}</div>}
      {enabled ? (
        <>
          <p className="settings-note">Two-factor authentication is on.</p>
          <form className="modal-form" onSubmit={disableMfa}>
            <label>Current password<input type="password" autoComplete="current-password" required value={disablePassword} onChange={(event) => setDisablePassword(event.target.value)} /></label>
            <label>Authenticator or recovery code<input required value={disableCode} onChange={(event) => setDisableCode(event.target.value)} placeholder="6-digit code or recovery code" /></label>
            <button className="danger-button" type="submit" disabled={busy}>Disable two-factor authentication</button>
          </form>
        </>
      ) : enrollData ? (
        <>
          <p className="settings-note">Add this secret to your authenticator app:</p>
          <p><code data-testid="mfa-secret">{enrollData.secret}</code></p>
          <p className="settings-note">Or enter this setup URI: <code>{enrollData.otpauth_uri}</code></p>
          <form className="modal-form" onSubmit={confirmEnroll}>
            <label>Authenticator code<input required inputMode="numeric" autoComplete="one-time-code" value={code} onChange={(event) => setCode(event.target.value)} placeholder="6-digit code" /></label>
            <button className="primary-button" type="submit" disabled={busy}>Confirm code</button>
          </form>
        </>
      ) : (
        <button className="secondary-button" type="button" onClick={startEnroll} disabled={busy}>Set up two-factor authentication</button>
      )}
      {recoveryCodes.length > 0 && (
        <div>
          <p className="settings-note">Save these recovery codes somewhere safe. Each can be used once instead of an authenticator code, and they will not be shown again.</p>
          <ul data-testid="mfa-recovery-codes">{recoveryCodes.map((recoveryCode) => <li key={recoveryCode}><code>{recoveryCode}</code></li>)}</ul>
        </div>
      )}
    </div>
  );
}

/* =========================================================
   SETTINGS
========================================================= */

function SettingsPage({ monthlyIncome, usingSavedIncomeSetting, expenseCategories, incomeCategories, onEditCategory, onToggleCategoryActive, mfaEnabled, onSessionCleared }) {
  return (
    <div className="page">

      <div className="page-heading">

        <div>
          <h2 className="title-with-icon">
            <Settings size={22} className="title-icon" />
            <span>Settings</span>
          </h2>

          <p>
            Update the information used to work out your monthly totals.
          </p>
        </div>

      </div>

      <div className="settings-grid">

        <div className="card settings-card">

          <h2>Your Account</h2>

          <div className="profile-large">

            <div className="profile-avatar large">
              S
            </div>

            <div>
              <strong>Your account</strong>
              <span>Your personal account</span>
            </div>

          </div>

        </div>

        <div className="card settings-card">
          <h2>Money Coming In</h2>
          <p>Add each payment you receive on the My Spending page. Your monthly total is worked out from those saved entries.</p>
          <div className="settings-income-total"><span>{usingSavedIncomeSetting ? "Saved monthly income amount" : "Money received this month"}</span><strong>{formatMoney(monthlyIncome)}</strong></div>
          <p className="settings-note">{usingSavedIncomeSetting ? "This is your saved monthly amount. It is not shown as a dated income entry in a category." : "This total changes when you add, edit, or remove an income entry."}</p>
        </div>

        <div className="card settings-card">
          <h2>Money groups</h2>
          <p>Rename your own groups, or hide and show groups. Default group names cannot be changed, but any group can be hidden.</p>
          {[...(expenseCategories || []), ...(incomeCategories || [])].map((category) => (
            <div className="privacy-record-row" key={`${category.kind}-${category.id}`}>
              <div><strong>{category.name}</strong><span>{category.kind === "income" ? "Money received" : "Money spent"}{category.is_default ? " · Default group" : ""}{category.is_active ? "" : " · Hidden"}</span></div>
              {!category.is_default && <button className="secondary-button" type="button" aria-label={`Edit ${category.name}`} onClick={() => onEditCategory(category)}>Edit</button>}
              <button className="secondary-button" type="button" aria-label={`${category.is_active ? "Deactivate" : "Activate"} ${category.name}`} onClick={() => onToggleCategoryActive(category)}>{category.is_active ? "Deactivate" : "Activate"}</button>
            </div>
          ))}
        </div>

        <MfaSettings mfaEnabled={mfaEnabled} onSessionCleared={onSessionCleared} />

      </div>

    </div>
  );
}

/* =========================================================
   MODAL
========================================================= */

function Modal({
  title,
  onClose,
  children,
}) {
  return (
    <div
      className="modal-overlay"
      onMouseDown={(event) => {
        if (
          event.target === event.currentTarget
        ) {
          onClose();
        }
      }}
    >

      <div className="modal">

        <div className="modal-header">

          <h2>{title}</h2>

          <button
            className="modal-close"
            onClick={onClose}
            title="Close"
          >
            <X size={18} />
          </button>

        </div>

        {children}

      </div>

    </div>
  );
}

export default App;