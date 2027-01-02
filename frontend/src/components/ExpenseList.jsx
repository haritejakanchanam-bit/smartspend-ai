import React from "react";
import { Pencil, Trash2, Receipt, Coins, Utensils, Car, ShoppingBag, House, Lightbulb, Pill, Gamepad2, BookOpen, SprayCan, Package } from "lucide-react";
import { formatMoney } from "../utils/formatters.js";

function ExpenseList({
  expenses,
  onEdit,
  onDelete,
  onAdd,
}) {
  if (!expenses.length) {
    return (
      <div className="empty-state">
        <div className="empty-icon">
          <Receipt size={36} />
        </div>

        <h3>Nothing added yet</h3>

        <p>
          Get started: 1) add money you received, 2) add something you spent, 3) look at your charts and tips.
        </p>
        <p>To add spending, enter the amount, choose what it was for, and save.</p>
        {onAdd && <button className="primary-button" onClick={onAdd}>Add your first spending</button>}
      </div>
    );
  }

  // Create icon components map
  const categoryIconComponents = {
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

  return (
    <div className="expense-list">

      {expenses.map((expense) => (
        <div
          className="expense-row"
          key={expense.id}
        >

          <div className="expense-left">

            <div
              className={`expense-icon ${expense.category
                ? expense.category.toLowerCase().replace(/\s+/g, "-")
                : ""}`}
            >
              {categoryIconComponents[expense.category] || <Coins size={17} />}
            </div>

            <div className="expense-info">

              <strong>
                {expense.description}
              </strong>

              <span className={`category-tag tag-${expense.category.toLowerCase().replace(/\s+/g, "-")}`}>
                {expense.category}
              </span>

            </div>

          </div>

          <div className="expense-right">

            <strong className="expense-amount">
              -{formatMoney(expense.amount)}
            </strong>

            <button
              className="icon-button edit"
              title="Edit"
              onClick={() => onEdit(expense)}
            >
              <Pencil size={14} />
            </button>

            <button
              className="icon-button delete"
              title="Delete"
              onClick={() => onDelete(expense.id)}
            >
              <Trash2 size={14} />
            </button>

          </div>

        </div>
      ))}

    </div>
  );
}

export default ExpenseList;