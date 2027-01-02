import React from "react";

function NavItem({
  icon,
  label,
  active,
  onClick,
  badge,
  ...rest
}) {
  return (
    <button
      className={`nav-item ${
        active ? "active" : ""
      }`}
      onClick={onClick}
      aria-label={label}
      {...rest}
    >
      <span className="nav-icon">
        {icon}
      </span>

      <span className="nav-label">{label}</span>
      {badge && <span className="nav-badge">{badge}</span>}
    </button>
  );
}

export default NavItem;