import React, { useMemo } from "react";
import { Calendar, Plus, Wallet, TrendingUp, CreditCard, PiggyBank, Sparkles } from "lucide-react";
import StatCard from "./StatCard.jsx";
import SpendingTrend from "./SpendingTrend.jsx";
import ExpenseList from "./ExpenseList.jsx";
import SpendingOverview from "./SpendingOverview.jsx";
import SavingsGoalCard from "./SavingsGoalCard.jsx";
import { formatMoney } from "../utils/formatters.js";
import { _baseTimeSnapshot } from "../utils/constants.js";

function DashboardPage({
  userName = "there",
  totalBalance = 0,
  monthlyIncome = 0,
  usingSavedIncomeSetting = false,
  totalSpent = 0,
  savings = 0,
  savingsRate = 0,
  expenses = [],
  categoryTotals = {},
  highestCategory = {},
  savingsGoal = {},
  onAddExpense = () => {},
  onEditExpense = () => {},
  onDeleteExpense = () => {},
  onEditGoal = () => {},
  onOpenCategory = () => {},
  expenseCategories = [],
}) {
  const transactionCount = expenses.length;
  const currentMonthLabel = useMemo(() => {
    const { baseMonth, baseYear } = _baseTimeSnapshot;
    return new Date(baseYear, baseMonth, 1).toLocaleString("en-IN", {
      month: "long",
      year: "numeric",
    });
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
          subtitle={`${(savingsRate ?? 0).toFixed(1)}% of your income is left after spending`}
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
              data-testid="add-spending-button"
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
              : <>You spent the most on <strong>{highestCategory?.category}</strong> ({formatMoney(highestCategory?.amount)}). A spending limit can help you keep track.</>}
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

export default DashboardPage;