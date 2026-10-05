import React, { useEffect, useMemo, useState } from "react";
import "./App.css";

/* =========================================================
   SMARTSPEND AI
   Complete frontend application
========================================================= */

const CATEGORIES = [
  "Food",
  "Transport",
  "Shopping",
  "Bills",
  "Entertainment",
  "Other",
];

const CATEGORY_ICONS = {
  Food: "🍔",
  Transport: "🚌",
  Shopping: "🛍️",
  Bills: "📄",
  Entertainment: "🎬",
  Other: "💰",
};

const DEFAULT_EXPENSES = [
  {
    id: 1,
    amount: 300,
    category: "Food",
    description: "Dinner",
    date: new Date().toISOString(),
  },
  {
    id: 2,
    amount: 100,
    category: "Transport",
    description: "Bus",
    date: new Date().toISOString(),
  },
];

const DEFAULT_SAVINGS_GOAL = {
  name: "Emergency Fund",
  target: 500000,
  saved: 0,
};

function formatMoney(value) {
  return `₹${Number(value || 0).toLocaleString("en-IN")}`;
}

function getMonthKey(date = new Date()) {
  const d = new Date(date);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

function App() {
  /* =========================================================
     GLOBAL STATE
  ========================================================= */

  const [activePage, setActivePage] = useState("Dashboard");

  const [expenses, setExpenses] = useState(() => {
    try {
      const saved = localStorage.getItem("smartspend_expenses");
      return saved ? JSON.parse(saved) : DEFAULT_EXPENSES;
    } catch {
      return DEFAULT_EXPENSES;
    }
  });

  const [monthlyIncome, setMonthlyIncome] = useState(() => {
    const saved = localStorage.getItem("smartspend_income");
    return saved ? Number(saved) : 90000;
  });

  const [monthlyBudget, setMonthlyBudget] = useState(() => {
    const saved = localStorage.getItem("smartspend_budget");
    return saved ? Number(saved) : 30000;
  });

  const [savingsGoal, setSavingsGoal] = useState(() => {
    try {
      const saved = localStorage.getItem("smartspend_goal");
      return saved ? JSON.parse(saved) : DEFAULT_SAVINGS_GOAL;
    } catch {
      return DEFAULT_SAVINGS_GOAL;
    }
  });

  const [showExpenseModal, setShowExpenseModal] = useState(false);
  const [showBudgetModal, setShowBudgetModal] = useState(false);
  const [showGoalModal, setShowGoalModal] = useState(false);

  const [editingExpense, setEditingExpense] = useState(null);

  const [expenseForm, setExpenseForm] = useState({
    amount: "",
    category: "Food",
    description: "",
    date: new Date().toISOString().slice(0, 10),
  });

  const [budgetValue, setBudgetValue] = useState(String(monthlyBudget));

  const [goalForm, setGoalForm] = useState({
    name: savingsGoal.name,
    target: String(savingsGoal.target),
    saved: String(savingsGoal.saved),
  });

  /* =========================================================
     LOCAL STORAGE
  ========================================================= */

  useEffect(() => {
    localStorage.setItem(
      "smartspend_expenses",
      JSON.stringify(expenses)
    );
  }, [expenses]);

  useEffect(() => {
    localStorage.setItem(
      "smartspend_income",
      String(monthlyIncome)
    );
  }, [monthlyIncome]);

  useEffect(() => {
    localStorage.setItem(
      "smartspend_budget",
      String(monthlyBudget)
    );
  }, [monthlyBudget]);

  useEffect(() => {
    localStorage.setItem(
      "smartspend_goal",
      JSON.stringify(savingsGoal)
    );
  }, [savingsGoal]);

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
    return currentMonthExpenses.reduce(
      (sum, expense) => sum + Number(expense.amount || 0),
      0
    );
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

    CATEGORIES.forEach((category) => {
      totals[category] = 0;
    });

    currentMonthExpenses.forEach((expense) => {
      totals[expense.category] =
        (totals[expense.category] || 0) +
        Number(expense.amount || 0);
    });

    return totals;
  }, [currentMonthExpenses]);

  const highestCategory = useMemo(() => {
    let highest = "Food";
    let highestAmount = 0;

    CATEGORIES.forEach((category) => {
      if (categoryTotals[category] > highestAmount) {
        highestAmount = categoryTotals[category];
        highest = category;
      }
    });

    return {
      category: highest,
      amount: highestAmount,
    };
  }, [categoryTotals]);

  const transactionCount = currentMonthExpenses.length;

  const dailyAverage = totalSpent / 30;

  /* =========================================================
     NAVIGATION
  ========================================================= */

  const navigate = (page) => {
    setActivePage(page);
    window.scrollTo({
      top: 0,
      behavior: "smooth",
    });
  };

  /* =========================================================
     EXPENSE FUNCTIONS
  ========================================================= */

  const openAddExpense = () => {
    setEditingExpense(null);

    setExpenseForm({
      amount: "",
      category: "Food",
      description: "",
      date: new Date().toISOString().slice(0, 10),
    });

    setShowExpenseModal(true);
  };

  const openEditExpense = (expense) => {
    setEditingExpense(expense);

    setExpenseForm({
      amount: String(expense.amount),
      category: expense.category,
      description: expense.description,
      date: new Date(expense.date).toISOString().slice(0, 10),
    });

    setShowExpenseModal(true);
  };

  const closeExpenseModal = () => {
    setShowExpenseModal(false);
    setEditingExpense(null);
  };

  const saveExpense = (event) => {
    event.preventDefault();

    const amount = Number(expenseForm.amount);

    if (!Number.isFinite(amount) || amount <= 0) {
      alert("Please enter a valid expense amount.");
      return;
    }

    if (!expenseForm.description.trim()) {
      alert("Please enter a description.");
      return;
    }

    if (!expenseForm.date) {
      alert("Please select an expense date.");
      return;
    }

    const selectedDate = new Date(`${expenseForm.date}T12:00:00`);
    if (Number.isNaN(selectedDate.getTime())) {
      alert("Please select a valid expense date.");
      return;
    }

    if (editingExpense) {
      setExpenses((current) =>
        current.map((expense) =>
          expense.id === editingExpense.id
            ? {
                ...expense,
                amount,
                category: expenseForm.category,
                description: expenseForm.description.trim(),
                date: selectedDate.toISOString(),
              }
            : expense
        )
      );
    } else {
      const newExpense = {
        id: Date.now(),
        amount,
        category: expenseForm.category,
        description: expenseForm.description.trim(),
        date: selectedDate.toISOString(),
      };

      setExpenses((current) => [
        newExpense,
        ...current,
      ]);
    }

    closeExpenseModal();
  };

  const deleteExpense = (id) => {
    const confirmed = window.confirm(
      "Delete this expense?"
    );

    if (!confirmed) return;

    setExpenses((current) =>
      current.filter((expense) => expense.id !== id)
    );
  };

  /* =========================================================
     BUDGET
  ========================================================= */

  const openBudgetModal = () => {
    setBudgetValue(String(monthlyBudget));
    setShowBudgetModal(true);
  };

  const saveBudget = (event) => {
    event.preventDefault();

    const value = Number(budgetValue);

    if (!Number.isFinite(value) || value <= 0) {
      alert("Please enter a valid monthly budget.");
      return;
    }

    setMonthlyBudget(value);
    setShowBudgetModal(false);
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

  const saveGoal = (event) => {
    event.preventDefault();

    const target = Number(goalForm.target);
    const saved = Number(goalForm.saved);

    if (!goalForm.name.trim()) {
      alert("Please enter a goal name.");
      return;
    }

    if (!Number.isFinite(target) || target <= 0) {
      alert("Please enter a valid target.");
      return;
    }

    if (!Number.isFinite(saved) || saved < 0) {
      alert("Please enter a valid saved amount.");
      return;
    }

    setSavingsGoal({
      name: goalForm.name.trim(),
      target,
      saved: Math.min(saved, target),
    });

    setShowGoalModal(false);
  };

  /* =========================================================
     LOGOUT
  ========================================================= */

  const logout = () => {
    const confirmed = window.confirm(
      "Are you sure you want to logout?"
    );

    if (!confirmed) return;

    alert("Logged out successfully.");
  };

  /* =========================================================
     PAGE TITLE
  ========================================================= */

  const pageTitle =
    activePage === "Dashboard"
      ? "Dashboard"
      : activePage;

  return (
    <div className="app-shell">

      {/* =====================================================
          SIDEBAR
      ===================================================== */}

      <aside className="sidebar">

        <div className="brand">
          <div className="brand-icon">₹</div>

          <div className="brand-name">
            SmartSpend
          </div>
        </div>

        <nav className="sidebar-nav">

          <NavItem
            icon="📊"
            label="Dashboard"
            active={activePage === "Dashboard"}
            onClick={() => navigate("Dashboard")}
          />

          <NavItem
            icon="💳"
            label="Expenses"
            active={activePage === "Expenses"}
            onClick={() => navigate("Expenses")}
          />

          <NavItem
            icon="📈"
            label="Analytics"
            active={activePage === "Analytics"}
            onClick={() => navigate("Analytics")}
          />

          <NavItem
            icon="✨"
            label="AI Insights"
            active={activePage === "AI Insights"}
            onClick={() => navigate("AI Insights")}
          />

          <NavItem
            icon="🎯"
            label="Budget"
            active={activePage === "Budget"}
            onClick={() => navigate("Budget")}
          />

          <NavItem
            icon="🏆"
            label="Savings Goals"
            active={activePage === "Savings Goals"}
            onClick={() => navigate("Savings Goals")}
          />

        </nav>

        <div className="sidebar-bottom">

          <NavItem
            icon="⚙️"
            label="Settings"
            active={activePage === "Settings"}
            onClick={() => navigate("Settings")}
          />

          <button
            className="nav-item logout-button"
            onClick={logout}
          >
            <span className="nav-icon">🚪</span>
            <span>Logout</span>
          </button>

        </div>

      </aside>

      {/* =====================================================
          MAIN CONTENT
      ===================================================== */}

      <main className="main-content">

        {/* TOP HEADER */}

        <header className="top-header">

          <div>
            <div className="welcome">
              Welcome back 👋
            </div>

            <h1>
              {pageTitle}
            </h1>
          </div>

          <div className="profile">

            <div className="profile-avatar">
              R
            </div>

            <div>
              <strong>ronaldo</strong>
              <span>Personal Account</span>
            </div>

          </div>

        </header>

        {/* ===================================================
            DASHBOARD
        =================================================== */}

        {activePage === "Dashboard" && (
          <DashboardPage
            totalBalance={totalBalance}
            monthlyIncome={monthlyIncome}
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

        {/* ===================================================
            SETTINGS
        =================================================== */}

        {activePage === "Settings" && (
          <SettingsPage
            monthlyIncome={monthlyIncome}
            setMonthlyIncome={setMonthlyIncome}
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
              ? "Edit Expense"
              : "Add Expense"
          }
          onClose={closeExpenseModal}
        >
          <form
            className="modal-form"
            onSubmit={saveExpense}
          >

            <label>
              Amount
              <input
                type="number"
                min="1"
                step="0.01"
                value={expenseForm.amount}
                onChange={(event) =>
                  setExpenseForm({
                    ...expenseForm,
                    amount: event.target.value,
                  })
                }
                placeholder="Enter amount"
                autoFocus
              />
            </label>

            <label>
              Category
              <select
                value={expenseForm.category}
                onChange={(event) =>
                  setExpenseForm({
                    ...expenseForm,
                    category: event.target.value,
                  })
                }
              >
                {CATEGORIES.map((category) => (
                  <option
                    key={category}
                    value={category}
                  >
                    {category}
                  </option>
                ))}
              </select>
            </label>

            <label>
              Expense Date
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
              Description
              <input
                type="text"
                value={expenseForm.description}
                onChange={(event) =>
                  setExpenseForm({
                    ...expenseForm,
                    description: event.target.value,
                  })
                }
                placeholder="e.g. Dinner"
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
                {editingExpense
                  ? "Update Expense"
                  : "Add Expense"}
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
          title="Set Monthly Budget"
          onClose={() => setShowBudgetModal(false)}
        >
          <form
            className="modal-form"
            onSubmit={saveBudget}
          >

            <p className="modal-description">
              Choose your monthly spending limit.
            </p>

            <label>
              Monthly Budget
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
              >
                Save Budget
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
          title="Edit Savings Goal"
          onClose={() => setShowGoalModal(false)}
        >
          <form
            className="modal-form"
            onSubmit={saveGoal}
          >

            <label>
              Goal Name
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
              Target Amount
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
              Amount Saved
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
              >
                Save Goal
              </button>

            </div>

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
}) {
  return (
    <button
      className={`nav-item ${
        active ? "active" : ""
      }`}
      onClick={onClick}
    >
      <span className="nav-icon">
        {icon}
      </span>

      <span>{label}</span>
    </button>
  );
}

/* =========================================================
   DASHBOARD PAGE
========================================================= */

function DashboardPage({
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
}) {
  return (
    <div className="page">

      {/* STATS */}

      <section className="stats-grid">

        <StatCard
          icon="💰"
          title="Total Balance"
          value={formatMoney(totalBalance)}
          subtitle="Available balance"
        />

        <StatCard
          icon="📥"
          title="Monthly Income"
          value={formatMoney(monthlyIncome)}
          subtitle="This month"
        />

        <StatCard
          icon="📤"
          title="Monthly Expenses"
          value={formatMoney(totalSpent)}
          subtitle="This month"
        />

        <StatCard
          icon="💎"
          title="Savings"
          value={formatMoney(savings)}
          subtitle={`${savingsRate.toFixed(1)}% savings rate`}
        />

      </section>

      {/* MAIN GRID */}

      <section className="dashboard-grid">

        <div className="card recent-expenses-card">

          <div className="card-header">

            <div>
              <h2>Recent Expenses</h2>
              <p>Your latest transactions</p>
            </div>

            <button
              className="primary-button"
              onClick={onAddExpense}
            >
              + Add Expense
            </button>

          </div>

          <ExpenseList
            expenses={expenses}
            onEdit={onEditExpense}
            onDelete={onDeleteExpense}
          />

        </div>

        <SpendingOverview
          categoryTotals={categoryTotals}
          totalSpent={totalSpent}
        />

      </section>

      {/* AI INSIGHT */}

      <div className="card ai-banner">

        <div className="ai-banner-icon">
          ✨
        </div>

        <div>
          <h3>AI Spending Insight</h3>

          <p>
            Your highest spending category is{" "}
            <strong>
              {highestCategory.category}
            </strong>{" "}
            at{" "}
            <strong>
              {formatMoney(highestCategory.amount)}
            </strong>
            . Consider setting a monthly budget to
            improve your savings rate.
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

/* =========================================================
   STAT CARD
========================================================= */

function StatCard({
  icon,
  title,
  value,
  subtitle,
}) {
  return (
    <div className="stat-card">

      <div className="stat-top">

        <div className="stat-icon">
          {icon}
        </div>

      </div>

      <div className="stat-title">
        {title}
      </div>

      <div className="stat-value">
        {value}
      </div>

      <div className="stat-subtitle">
        {subtitle}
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
}) {
  if (!expenses.length) {
    return (
      <div className="empty-state">
        <div className="empty-icon">
          🧾
        </div>

        <h3>No expenses yet</h3>

        <p>
          Add your first expense to start tracking.
        </p>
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
              {CATEGORY_ICONS[expense.category]}
            </div>

            <div className="expense-info">

              <strong>
                {expense.description}
              </strong>

              <span>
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
              ✏️
            </button>

            <button
              className="icon-button delete"
              title="Delete"
              onClick={() => onDelete(expense.id)}
            >
              ×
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
}) {
  const categoryPercentages = {};

  CATEGORIES.forEach((category) => {
    categoryPercentages[category] =
      totalSpent > 0
        ? (categoryTotals[category] / totalSpent) * 100
        : 0;
  });

  const food = categoryPercentages.Food || 0;
  const transport =
    categoryPercentages.Transport || 0;

  const gradient =
    totalSpent > 0
      ? `conic-gradient(
          #4f46e5 0% ${food}%,
          #06b6d4 ${food}% ${food + transport}%,
          #f59e0b ${food + transport}% 100%
        )`
      : "#e9edf3";

  return (
    <div className="card spending-card">

      <div className="card-header simple">
        <div>
          <h2>Spending Overview</h2>
          <p>Your spending breakdown</p>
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

            <span>Total spent</span>

          </div>
        </div>

      </div>

      <div className="category-legend">

        {CATEGORIES.map((category) => (
          <div
            className="legend-row"
            key={category}
          >

            <div className="legend-name">

              <span
                className={`legend-dot ${category
                  .toLowerCase()
                  .replace(/\s+/g, "-")}`}
              />

              {category}

            </div>

            <strong>
              {categoryPercentages[
                category
              ].toFixed(1)}
              %
            </strong>

          </div>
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
          <h2>
            🏆 {savingsGoal.name}
          </h2>

          <p>
            Your savings goal progress
          </p>
        </div>

        <button
          className="secondary-button"
          onClick={onEdit}
        >
          Edit Goal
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

          <strong>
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
}) {
  const total = expenses.reduce(
    (sum, expense) =>
      sum + Number(expense.amount || 0),
    0
  );

  return (
    <div className="page">

      <div className="page-heading">

        <div>
          <h2>Expenses</h2>

          <p>
            Manage all your transactions.
          </p>
        </div>

        <button
          className="primary-button"
          onClick={onAddExpense}
        >
          + Add Expense
        </button>

      </div>

      <div className="summary-strip">

        <div>
          <span>Total Transactions</span>
          <strong>{expenses.length}</strong>
        </div>

        <div>
          <span>Total Spending</span>
          <strong>{formatMoney(total)}</strong>
        </div>

      </div>

      <div className="card full-card">

        <ExpenseList
          expenses={expenses}
          onEdit={onEditExpense}
          onDelete={onDeleteExpense}
        />

      </div>

    </div>
  );
}

/* =========================================================
   ANALYTICS PAGE
========================================================= */

function AnalyticsPage({ expenses }) {
  // Fixed academic-project reporting period: March 2026 to October 2026.
  const months = useMemo(() => {
    return Array.from({ length: 8 }, (_, index) => {
      const monthIndex = index + 2; // March = 2
      const date = new Date(2026, monthIndex, 1);

      return {
        key: `2026-${String(monthIndex + 1).padStart(2, "0")}`,
        label: date.toLocaleString("en-US", { month: "short" }),
        fullLabel: date.toLocaleString("en-US", { month: "long" }),
      };
    });
  }, []);

  const monthlyData = useMemo(() => {
    return months.map((month) => {
      const row = { ...month, total: 0 };

      CATEGORIES.forEach((category) => {
        row[category] = 0;
      });

      expenses.forEach((expense) => {
        if (getMonthKey(expense.date) !== month.key) return;

        const category = CATEGORIES.includes(expense.category)
          ? expense.category
          : "Other";
        const amount = Number(expense.amount || 0);

        row[category] += amount;
        row.total += amount;
      });

      return row;
    });
  }, [expenses, months]);

  const categoryTotals = useMemo(() => {
    const totals = Object.fromEntries(
      CATEGORIES.map((category) => [category, 0])
    );

    monthlyData.forEach((month) => {
      CATEGORIES.forEach((category) => {
        totals[category] += month[category];
      });
    });

    return totals;
  }, [monthlyData]);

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

  const topCategory = [...CATEGORIES].sort(
    (a, b) => categoryTotals[b] - categoryTotals[a]
  )[0];

  return (
    <div className="page analytics-page">

      {/* HEADER */}
      <section className="analytics-title-section">
        <div>
          <div className="analytics-kicker">
            FINANCIAL OVERVIEW
          </div>
          <h2>📊 Spending Analytics</h2>
          <p>March 2026 – October 2026</p>
        </div>

        <div className="analytics-period">
          <span>Analysis Period</span>
          <strong>Mar – Oct 2026</strong>
        </div>
      </section>

      {/* SUMMARY */}
      <section className="analytics-summary-cards">
        <div className="analytics-summary-card">
          <span>Total Spending</span>
          <strong>{formatMoney(totalSpending)}</strong>
          <small>March – October</small>
        </div>

        <div className="analytics-summary-card">
          <span>Monthly Average</span>
          <strong>{formatMoney(monthlyAverage)}</strong>
          <small>
            {activeMonths} active month{activeMonths === 1 ? "" : "s"}
          </small>
        </div>

        <div className="analytics-summary-card">
          <span>Transactions</span>
          <strong>{transactionCount}</strong>
          <small>March – October</small>
        </div>
      </section>

      {/* MONTHLY CHART */}
      <section className="analytics-panel">
        <div className="analytics-panel-header">
          <div>
            <div className="analytics-kicker">
              MONTHLY CATEGORY SPENDING
            </div>
            <h3>Monthly Spending</h3>
            <p>
              Clear monthly spending from March through October 2026.
            </p>
          </div>

          <div className="chart-legend">
            <span>
              <i className="legend-square" />
              Total Spending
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
                    title={`${month.fullLabel} 2026: ${formatMoney(month.total)}`}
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
              SPENDING BY CATEGORY
            </div>
            <h3>Category Breakdown</h3>
            <p>
              Food, Transport, Shopping, Bills, Entertainment and Other.
            </p>
          </div>
        </div>

        <div className="category-breakdown-list">
          {CATEGORIES.map((category) => {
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
              MONTH-BY-MONTH BREAKDOWN
            </div>
            <h3>Exact Monthly Category Spending</h3>
            <p>
              Exact amounts for every category in every month.
            </p>
          </div>
        </div>

        <div className="analytics-table-wrapper">
          <table className="analytics-table">
            <thead>
              <tr>
                <th>Month</th>
                {CATEGORIES.map((category) => (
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
                    <small>2026</small>
                  </td>

                  {CATEGORIES.map((category) => (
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
                  <strong>Grand Total</strong>
                </td>

                {CATEGORIES.map((category) => (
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
        <span>📌</span>
        <div>
          <strong>Highest spending category:</strong>{" "}
          {categoryTotals[topCategory] > 0
            ? `${topCategory} — ${formatMoney(categoryTotals[topCategory])}`
            : "No spending recorded yet"}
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
  monthlyBudget,
  budgetRemaining,
  highestCategory,
  categoryTotals,
  savingsRate,
}) {
  const budgetPercentage =
    monthlyBudget > 0
      ? (totalSpent / monthlyBudget) * 100
      : 0;

  const suggestions = [];

  if (budgetPercentage >= 80) {
    suggestions.push(
      "You are close to your monthly budget. Consider reducing non-essential spending."
    );
  } else {
    suggestions.push(
      "Your spending is currently within your monthly budget."
    );
  }

  if (highestCategory.amount > 0) {
    suggestions.push(
      `${highestCategory.category} is your highest spending category at ${formatMoney(
        highestCategory.amount
      )}.`
    );
  }

  if (savingsRate >= 20) {
    suggestions.push(
      `Your savings rate is ${savingsRate.toFixed(
        1
      )}%, which is a strong starting point.`
    );
  } else {
    suggestions.push(
      "Try increasing your savings rate by reducing unnecessary expenses."
    );
  }

  const secondHighest = [...CATEGORIES]
    .sort(
      (a, b) =>
        (categoryTotals[b] || 0) -
        (categoryTotals[a] || 0)
    )
    .find(
      (category) =>
        category !== highestCategory.category &&
        categoryTotals[category] > 0
    );

  if (secondHighest) {
    suggestions.push(
      `${secondHighest} is your second-highest spending category.`
    );
  }

  return (
    <div className="page">

      <div className="page-heading">

        <div>
          <h2>✨ AI Insights</h2>

          <p>
            Smart observations based on your spending.
          </p>
        </div>

      </div>

      <div className="insight-hero card">

        <div className="big-ai-icon">
          ✨
        </div>

        <div>

          <h2>
            Your SmartSpend Analysis
          </h2>

          <p>
            Here are some useful observations
            about your current financial activity.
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

        <h2>Recommended Focus</h2>

        <div className="recommendation">

          <div className="recommendation-icon">
            🎯
          </div>

          <div>

            <strong>
              Keep at least{" "}
              {formatMoney(
                Math.max(
                  monthlyBudget -
                    totalSpent,
                  0
                )
              )}{" "}
              available in your budget.
            </strong>

            <p>
              Remaining budget:{" "}
              {formatMoney(budgetRemaining)}
            </p>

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

            <h2>🎯 Budget Manager</h2>

            <p>
              Control your spending and stay on track
              every month.
            </p>

          </div>

          <button
            className="primary-button"
            onClick={onEditBudget}
          >
            Set Monthly Budget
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
                {budgetUsedPercent.toFixed(0)}%
              </strong>

              <span>used</span>

            </div>

          </div>

          <div className="budget-numbers">

            <div className="budget-number-card">
              <span>Monthly Budget</span>
              <strong>
                {formatMoney(monthlyBudget)}
              </strong>
            </div>

            <div className="budget-number-card">
              <span>Spent</span>
              <strong>
                {formatMoney(totalSpent)}
              </strong>
            </div>

            <div className="budget-number-card">
              <span>Remaining</span>
              <strong>
                {formatMoney(budgetRemaining)}
              </strong>
            </div>

            <div className="budget-number-card">
              <span>Status</span>
              <strong
                className={
                  budgetUsedPercent >= 100
                    ? "danger-text"
                    : "success-text"
                }
              >
                {budgetUsedPercent >= 100
                  ? "Over budget"
                  : "On track"}
              </strong>
            </div>

          </div>

        </div>

      </div>

      <div className="card category-budget-guide">

        <div className="card-header simple">

          <div>
            <h2>Category Budget Guide</h2>

            <p>
              Your current spending by category.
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

      {CATEGORIES.map((category) => {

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
          <h2>🏆 Savings Goals</h2>

          <p>
            Track progress toward your financial goals.
          </p>
        </div>

        <button
          className="primary-button"
          onClick={onEditGoal}
        >
          Edit Goal
        </button>

      </div>

      <div className="goal-large card">

        <div className="goal-large-icon">
          🏆
        </div>

        <h2>
          {savingsGoal.name}
        </h2>

        <p>
          {formatMoney(savingsGoal.saved)} of{" "}
          {formatMoney(savingsGoal.target)}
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

      </div>

    </div>
  );
}

/* =========================================================
   SETTINGS
========================================================= */

function SettingsPage({
  monthlyIncome,
  setMonthlyIncome,
}) {
  const [income, setIncome] = useState(
    String(monthlyIncome)
  );

  const saveIncome = () => {
    const value = Number(income);

    if (!Number.isFinite(value) || value <= 0) {
      alert("Enter a valid income.");
      return;
    }

    setMonthlyIncome(value);
    alert("Monthly income updated.");
  };

  return (
    <div className="page">

      <div className="page-heading">

        <div>
          <h2>⚙️ Settings</h2>

          <p>
            Manage your SmartSpend account preferences.
          </p>
        </div>

      </div>

      <div className="settings-grid">

        <div className="card settings-card">

          <h2>Personal Account</h2>

          <div className="profile-large">

            <div className="profile-avatar large">
              R
            </div>

            <div>
              <strong>ronaldo</strong>
              <span>Personal Account</span>
            </div>

          </div>

        </div>

        <div className="card settings-card">

          <h2>Monthly Income</h2>

          <p>
            Set the income used for your dashboard
            calculations.
          </p>

          <label>
            Monthly Income

            <input
              type="number"
              value={income}
              onChange={(event) =>
                setIncome(event.target.value)
              }
            />

          </label>

          <button
            className="primary-button"
            onClick={saveIncome}
          >
            Save Income
          </button>

        </div>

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
          >
            ×
          </button>

        </div>

        {children}

      </div>

    </div>
  );
}

export default App;