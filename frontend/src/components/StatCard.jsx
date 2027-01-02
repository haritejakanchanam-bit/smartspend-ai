import React from "react";

function StatCard({
  icon,
  title,
  value,
  subtitle,
  variant = "indigo",
  trend,
  trendType = "neutral",
}) {
  return (
    <div className={`stat-card stat-card-${variant}`}>

      <div className="stat-top">
        <span className="stat-title">{title}</span>
        <div className={`stat-icon stat-icon-${variant}`}>
          {icon}
        </div>
      </div>

      <div className="stat-value">
        {value}
      </div>

      <div className="stat-bottom">
        {trend && (
          <span className={`trend-pill trend-${trendType}`}>
            {trendType === "up" ? "↑" : trendType === "down" ? "↓" : "•"} {trend}
          </span>
        )}
        <span className="stat-subtitle">
          {subtitle}
        </span>
      </div>

    </div>
  );
}

export default StatCard;