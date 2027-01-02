import React, { useMemo } from "react";
import { formatMoney } from "../utils/formatters.js";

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

export default SpendingTrend;