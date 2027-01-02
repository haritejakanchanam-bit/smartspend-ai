import React from "react";
import { Trophy } from "lucide-react";
import { formatMoney } from "../utils/formatters.js";

function SavingsGoalCard({
  savingsGoal,
  onEdit,
}) {
  const percentage =
    savingsGoal?.target > 0
      ? Math.min(
          (savingsGoal?.saved /
            savingsGoal.target) *
            100,
          100
        )
      : 0;

  const remaining = Math.max(
    (savingsGoal?.target || 0) -
      (savingsGoal?.saved || 0),
    0
  );

  return (
    <div className="card savings-goal-card">

      <div className="card-header">

        <div>
          <h2 className="title-with-icon">
            <Trophy size={20} className="title-icon trophy-color" />
            <span>{savingsGoal?.name || "Savings Goal"}</span>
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

export default SavingsGoalCard;