import React from "react";
import { Target } from "lucide-react";
import CategoryBudgetRows from "./CategoryBudgetRows.jsx";
import { formatMoney } from "../utils/formatters.js";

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

export default BudgetPage;