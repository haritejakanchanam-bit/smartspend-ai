import React from "react";
import { Plus, Banknote, Package } from "lucide-react";
import ExpenseList from "./ExpenseList.jsx";
import { formatMoney, sumAmounts } from "../utils/formatters.js";
import { CATEGORY_ICONS, INCOME_ICONS } from "../utils/constants.js";

function ExpensesPage({
  expenses,
  onAddExpense,
  onEditExpense,
  onDeleteExpense,
  incomeTransactions,
  expenseCategories,
  incomeCategories,
  onOpenCategory,
  onAddIncome,
  onAddCategory,
}) {
  const total = sumAmounts(expenses);

  return (
    <div className="page">

      <div className="page-heading">

        <div>
          <h2>My Spending</h2>

          <p>
            Add, change, or remove the money you have spent.
          </p>
        </div>

        <button
          className="primary-button"
          data-testid="add-spending-button"
          onClick={onAddExpense}
        >
          + Add Spending
        </button>

      </div>

      <div className="summary-strip">

        <div>
          <span>Times You Spent</span>
          <strong>{expenses.length}</strong>
        </div>

        <div>
          <span>Money Spent</span>
          <strong>{formatMoney(total)}</strong>
        </div>

      </div>

      <div className="card full-card">

        <ExpenseList
          expenses={expenses}
          onEdit={onEditExpense}
          onDelete={onDeleteExpense}
          onAdd={onAddExpense}
        />

      </div>

      <div className="category-groups">
        <section className="card category-group-card">
          <div className="card-header"><div><h2>Spending groups</h2><p>Choose a group to see its money and entries.</p></div><button type="button" className="secondary-button" onClick={() => onAddCategory("expense")}><Plus size={14} /> Add group</button></div>
          <div className="category-tile-grid">
            {expenseCategories.map((category, index) => {
              const total = sumAmounts(expenses.filter((item) => item.category_id === category.id));
              return (
                <button
                  className="category-tile"
                  type="button"
                  key={category.id}
                  onClick={() => onOpenCategory(category)}
                  aria-label={`View ${category.name} group details`}
                >
                  <span className="category-tile-icon" style={{ "--category-color": `hsl(${index * 37 % 360} 58% 48%)` }}>{CATEGORY_ICONS[category.name] || <Package size={17} />}</span>
                  <span><strong>{category.name}</strong><small>{category.description || "See entries in this group"}</small></span>
                  <b>{formatMoney(total)}</b>
                </button>
              );
            })}
          </div>
        </section>
        <section className="card category-group-card">
          <div className="card-header"><div><h2>Money received</h2><p>Choose a group to see income you added.</p></div><div className="button-group"><button type="button" className="secondary-button" onClick={() => onAddCategory("income")}><Plus size={14} /> Add group</button><button type="button" className="secondary-button" onClick={onAddIncome}><Plus size={14} /> Add income</button></div></div>
          <div className="category-tile-grid">
            {incomeCategories.map((category, index) => {
              const total = sumAmounts(incomeTransactions.filter((item) => item.category_id === category.id));
              return <button className="category-tile" type="button" key={category.id} onClick={() => onOpenCategory(category)}>
                <span className="category-tile-icon income" style={{ "--category-color": `hsl(${index * 49 + 120} 52% 42%)` }}>{INCOME_ICONS[category.name] || <Banknote size={17} />}</span>
                <span><strong>{category.name}</strong><small>{category.description || "See entries in this group"}</small></span>
                <b>{formatMoney(total)}</b>
              </button>;
            })}
          </div>
        </section>
      </div>

    </div>
  );
}

export default ExpensesPage;