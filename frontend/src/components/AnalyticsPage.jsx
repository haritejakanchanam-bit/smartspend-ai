import React, { useMemo } from "react";
import { LineChart, Sparkles } from "lucide-react";
import { CATEGORIES, CATEGORY_ICONS, formatMoney, getMonthKey } from "../App.jsx";

// Module-level snapshot initialized once at load time
const _baseTimeSnapshot = (() => {
  const now = new Date();
  return { baseMonth: now.getMonth(), baseYear: now.getFullYear() };
})();

function AnalyticsPage({ expenses }) {
  const { baseMonth, baseYear } = _baseTimeSnapshot;
  const months = useMemo(() => {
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
                  <button
                    className="analytics-chart-column"
                    key={month.key}
                    tabIndex={0}
                    role="button"
                    aria-label={`${month.fullLabel}: ${formatMoney(month.total)}`}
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
                  </button>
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

        <div className="analytics-table-wrapper">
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

export default AnalyticsPage;