import React, { useState, useEffect } from "react";
import { Sparkles, Target } from "lucide-react";
import { fetchAIInsights } from "../api.js";
import { formatMoney } from "../utils/formatters.js";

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

export default AIInsightsPage;