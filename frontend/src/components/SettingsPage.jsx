import React from "react";
import { Settings } from "lucide-react";
import { formatMoney } from "../utils/formatters.js";

function SettingsPage({ monthlyIncome, usingSavedIncomeSetting }) {
  return (
    <div className="page">

      <div className="page-heading">

        <div>
          <h2 className="title-with-icon">
            <Settings size={22} className="title-icon" />
            <span>Settings</span>
          </h2>

          <p>
            Update the information used to work out your monthly totals.
          </p>
        </div>

      </div>

      <div className="settings-grid">

        <div className="card settings-card">

          <h2>Your Account</h2>

          <div className="profile-large">

            <div className="profile-avatar large">
              S
            </div>

            <div>
              <strong>Your account</strong>
              <span>Your personal account</span>
            </div>

          </div>

        </div>

        <div className="card settings-card">
          <h2>Money Coming In</h2>
          <p>Add each payment you receive on the My Spending page. Your monthly total is worked out from those saved entries.</p>
          <div className="settings-income-total"><span>{usingSavedIncomeSetting ? "Saved monthly income amount" : "Money received this month"}</span><strong>{formatMoney(monthlyIncome)}</strong></div>
          <p className="settings-note">{usingSavedIncomeSetting ? "This is your saved monthly amount. It is not shown as a dated income entry in a category." : "This total changes when you add, edit, or remove an income entry."}</p>
        </div>

      </div>

    </div>
  );
}

export default SettingsPage;