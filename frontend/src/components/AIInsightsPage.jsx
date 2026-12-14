import React from "react";
import { Sparkles, Target } from "lucide-react";
import { formatMoney } from "../App.jsx";

function AIInsightsPage({
  totalSpent,
  monthlyIncome,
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

  if (totalSpent === 0) {
    suggestions.push("Add the money you spend to get tips based on your own numbers.");
  } else if (monthlyBudget <= 0) {
    suggestions.push("You have spent money this month. Set a spending limit to see how much you have left.");
  } else if (budgetPercentage >= 80) {
    suggestions.push(
      "You are close to your spending limit. You can slow down to stay within it."
    );
  } else {
    suggestions.push(
      "You are still within your spending limit. Keep it up."
    );
  }

  if (highestCategory.amount > 0) {
    suggestions.push(
      `You spent the most on ${highestCategory.category}: ${formatMoney(
        highestCategory.amount
      )}.`
    );
  }

  if (monthlyIncome <= 0) {
    suggestions.push("Add money you received on My Spending to see how much is left after spending.");
  } else if (savingsRate >= 20) {
    suggestions.push(
      `You have about ${savingsRate.toFixed(1)}% of your income left after spending. Nice work.`
    );
  } else {
    suggestions.push(
      "You have less than 20% of your income left. Look for one small way to spend less."
    );
  }

  const secondHighest = Object.keys(categoryTotals)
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
      `After ${highestCategory.category}, you spent the most on ${secondHighest}.`
    );
  }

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

export default AIInsightsPage;