import React from "react";
import { Pencil, Trash2, X, HandCoins, Package, Utensils, Car, ShoppingBag, House, Lightbulb, Pill, Gamepad2, BookOpen, SprayCan, Banknote, BriefcaseBusiness, Laptop, ChartNoAxesCombined, Gift } from "lucide-react";
import { formatMoney } from "../utils/formatters.js";

function CategoryDetail({ category, summary, transactions, totalCount, period, search, page, busy, customStart, customEnd, onClose, onPeriodChange, onSearchChange, onCustomStart, onCustomEnd, onApplyCustom, onNext, onPrevious, onEdit, onDelete }) {
  const incomeIconComponents = {
    Salary: <Banknote size={17} />,
    "Business Income": <BriefcaseBusiness size={17} />,
    "Freelance Income": <Laptop size={17} />,
    Investments: <ChartNoAxesCombined size={17} />,
    Gifts: <Gift size={17} />,
    "Other Income": <HandCoins size={17} />,
  };

  const expenseIconComponents = {
    Food: <Utensils size={17} />,
    Travel: <Car size={17} />,
    Shopping: <ShoppingBag size={17} />,
    Home: <House size={17} />,
    Bills: <Lightbulb size={17} />,
    Health: <Pill size={17} />,
    Entertainment: <Gamepad2 size={17} />,
    Education: <BookOpen size={17} />,
    "Personal Care": <SprayCan size={17} />,
    "Other Expenses": <Package size={17} />,
  };

  const icon = category.kind === "income"
    ? (incomeIconComponents[category.name] || <HandCoins size={17} />)
    : (expenseIconComponents[category.name] || <Package size={17} />);

  const max = Math.max(Number(summary?.current_month || 0), Number(summary?.previous_month || 0), 1);

  return (
    <div className="category-detail-overlay" role="dialog" aria-modal="true" aria-label={`${category.name} details`} onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }} onKeyDown={(event) => { if (event.key === "Escape") onClose(); }}>
      <section className="category-detail-card">
        <header className="category-detail-header">
          <div className="category-detail-title">
            <span className="category-tile-icon">{icon}</span>
            <div>
              <h2>{category.name} {category.kind === "income" ? "Income" : "Spending"}</h2>
              <p>{category.description || (category.kind === "income" ? "Money you received in this group." : "Money you spent in this group.")}</p>
            </div>
          </div>
          <button className="modal-close" type="button" onClick={onClose} aria-label="Close category details"><X size={18} /></button>
        </header>
        <p className="category-simple-explanation">{category.kind === "income" ? `This is all the money you received as ${category.name.toLowerCase()}.` : `This is all the money you spent on ${category.name.toLowerCase()}.`}</p>
        {busy && <div className="category-loading">Loading saved entries…</div>}
        <div className="category-summary-grid">
          <div><span>Total {category.kind === "income" ? "received" : "spent"}</span><strong>{formatMoney(summary?.total)}</strong></div>
          <div><span>This month</span><strong>{formatMoney(summary?.current_month)}</strong></div>
          <div><span>Last month</span><strong>{formatMoney(summary?.previous_month)}</strong></div>
          <div><span>Entries</span><strong>{summary?.transaction_count || 0}</strong></div>
        </div>
        <section className="category-chart-block">
          <div className="category-chart-heading"><h3>{category.kind === "income" ? "Money received" : "Money spent"}</h3><p>Compare this month with last month.</p></div>
          <div className="category-comparison-chart" role="img" aria-label="Bar chart comparing this month and last month">
            {[{ label: "Last month", amount: Number(summary?.previous_month || 0) }, { label: "This month", amount: Number(summary?.current_month || 0) }].map((bar) => (
              <div className="category-chart-bar-wrap" key={bar.label}>
                <strong>{formatMoney(bar.amount)}</strong>
                <div className="category-chart-bar-track">
                  <div className={`category-chart-bar ${bar.label === "This month" ? "current" : ""}`} style={{ height: `${bar.amount ? Math.max(bar.amount / max * 100, 5) : 0}%` }} />
                </div>
                <small>{bar.label}</small>
              </div>
            ))}
          </div>
        </section>
        <div className="category-transactions-heading">
          <div>
            <h3>Entries in this group</h3>
            <p>Each row shows the date, note, and amount.</p>
          </div>
          <input aria-label="Search notes" placeholder="Search notes…" value={search} onChange={(event) => onSearchChange(event.target.value)} />
        </div>
        <div className="category-filters" aria-label="Filter by date">
          {["all", "today", "week", "month", "last_month", "custom"].map((value) => (
            <button type="button" key={value} className={period === value ? "selected" : ""} onClick={() => onPeriodChange(value)}>
              {({ all: "All time", today: "Today", week: "This week", month: "This month", last_month: "Last month", custom: "Choose dates" })[value]}
            </button>
          ))}
          {period === "custom" && (
            <>
              <label>From<input type="date" value={customStart} onChange={(event) => onCustomStart(event.target.value)} /></label>
              <label>To<input type="date" value={customEnd} onChange={(event) => onCustomEnd(event.target.value)} /></label>
              <button type="button" onClick={onApplyCustom}>Apply dates</button>
            </>
          )}
        </div>
        <div className="category-filter-summary"><span>Money in these dates</span><strong>{formatMoney(summary?.filtered_total)}</strong><small>{summary?.filtered_count || 0} entr{summary?.filtered_count === 1 ? "y" : "ies"}</small></div>
        <div className="category-transaction-list">
          {!transactions.length && !busy ? (
            <p className="category-empty">No entries match these dates yet.</p>
          ) : (
            transactions.map((item) => (
              <div className="category-transaction-row" key={`${item.kind}-${item.id}`}>
                <span className="category-transaction-date">{item.transaction_date ? new Date(`${item.transaction_date}T12:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "Date not saved"}</span>
                <span className="category-transaction-description">
                  <strong>{item.description || "No note"}</strong>
                  {item.notes && <small>{item.notes}</small>}
                </span>
                <strong className={item.kind === "income" ? "income-amount" : "expense-amount"}>{item.kind === "income" ? "+" : "−"}{formatMoney(item.amount)}</strong>
                <button className="icon-button edit" type="button" title="Edit entry" onClick={() => onEdit(item)}><Pencil size={14} /></button>
                <button className="icon-button delete" type="button" title="Delete entry" onClick={() => onDelete(item)}><Trash2 size={14} /></button>
              </div>
            ))
          )}
        </div>
        <footer className="category-pagination">
          <span>{totalCount} entr{totalCount === 1 ? "y" : "ies"} · Page {page + 1}</span>
          <div>
            <button type="button" className="secondary-button" disabled={page === 0 || busy} onClick={onPrevious}>Previous</button>
            <button type="button" className="secondary-button" disabled={(page + 1) * 20 >= totalCount || busy} onClick={onNext}>Next</button>
          </div>
        </footer>
      </section>
    </div>
  );
}

export default CategoryDetail;