import React, { useMemo } from "react";
import { formatMoney } from "../utils/formatters.js";

function SpendingOverview({
  categoryTotals,
  totalSpent,
  categories,
  onOpenCategory,
}) {
  const categoryColors = useMemo(() => ({
    Food: "#f43f5e",
    Travel: "#06b6d4",
    Shopping: "#8b5cf6",
    Bills: "#f59e0b",
    Entertainment: "#10b981",
    "Other Expenses": "#64748b",
  }), []);

  const names = (categories || []).map((category) => category.name);

  const categoryPercentages = useMemo(() => {
    const percentages = {};
    names.forEach((category) => {
      percentages[category] =
        totalSpent > 0
          ? (categoryTotals[category] / totalSpent) * 100
          : 0;
    });
    return percentages;
  }, [categoryTotals, totalSpent, names]);

  const gradient = useMemo(() => {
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
  }, [categoryTotals, totalSpent, names, categoryColors]);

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

        {(categories || []).map((category, index) => (
          <button className="legend-row category-legend-button" data-testid={category.name.toLowerCase().replace(/\s+/g, "-")} aria-label={`Open ${category.name} details`} type="button" key={category.id} onClick={() => onOpenCategory(category)} title={`Open ${category.name} details`}>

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

export default SpendingOverview;