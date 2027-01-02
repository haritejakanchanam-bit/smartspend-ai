import React from "react";
import { formatMoney } from "../utils/formatters.js";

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

export default CategoryBudgetRows;