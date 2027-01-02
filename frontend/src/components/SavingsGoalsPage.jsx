import React from "react";
import { Trophy } from "lucide-react";
import { formatMoney } from "../utils/formatters.js";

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
          <h2 className="title-with-icon">
            <Trophy size={22} className="title-icon trophy-color" />
            <span>My Savings Goal</span>
          </h2>

          <p>
            Pick something you want to save for and watch your progress grow.
          </p>
        </div>

        <button
          className="primary-button"
          onClick={onEditGoal}
        >
          Change Goal
        </button>

      </div>

      <div className="goal-large card">

        <div className="goal-large-icon">
          <Trophy size={42} />
        </div>

        <h2>{savingsGoal.name}</h2>

        <p>
          {savingsGoal.target > 0
            ? `${formatMoney(savingsGoal.saved)} saved out of ${formatMoney(savingsGoal.target)}`
            : "Choose what you are saving for and how much you need."}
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
        <p>{savingsGoal.target > 0 ? "This is how much of your goal you have saved." : "Your progress will show here after you set a goal."}</p>

      </div>

    </div>
  );
}

export default SavingsGoalsPage;