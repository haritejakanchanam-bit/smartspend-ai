import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import React from 'react'

import DashboardPage from './DashboardPage.jsx'
import StatCard from './StatCard.jsx'
import ExpenseList from './ExpenseList.jsx'
import ExpensesPage from './ExpensesPage.jsx'
import Modal from './Modal.jsx'
import NavItem from './NavItem.jsx'

describe('DashboardPage', () => {
  beforeEach(() => {
    vi.spyOn(localStorage, 'getItem').mockImplementation(() => null)
    vi.spyOn(localStorage, 'setItem').mockImplementation(() => '')
  })

  it('renders without crashing', () => {
    render(<DashboardPage userName="Test User" totalBalance={1000} monthlyIncome={5000} />)
    expect(screen.getByText(/Test User/)).toBeInTheDocument()
  })

  it('displays total balance', () => {
    render(<DashboardPage userName="Test User" totalBalance={1000} monthlyIncome={5000} />)
    const balanceText = screen.getByText(/1,000/)
    expect(balanceText).toBeInTheDocument()
  })
})

describe('StatCard', () => {
  it('renders with correct props', () => {
    render(<StatCard title="Total Spent" value="₹500.00" />)
    expect(screen.getByText('Total Spent')).toBeInTheDocument()
    expect(screen.getByText('₹500.00')).toBeInTheDocument()
  })

  it('renders numeric value', () => {
    render(<StatCard title="Savings" value="₂₀₀₀.₀₀" />)
    expect(screen.getByText('Savings')).toBeInTheDocument()
  })
})

describe('ExpenseList', () => {
  it('renders without crashing', () => {
    render(
      <ExpenseList
        expenses={[]}
        onEdit={() => {}}
        onDelete={() => {}}
        onAdd={() => {}}
      />
    )
  })

  it('renders empty state when no expenses', () => {
    render(
      <ExpenseList
        expenses={[]}
        onEdit={() => {}}
        onDelete={() => {}}
        onAdd={() => {}}
      />
    )
    const emptyText = screen.getByText(/Nothing added yet/i) || screen.getByText('Nothing added yet')
    expect(emptyText).toBeInTheDocument()
  })
})

describe('ExpensesPage', () => {
  it('renders spending summary', () => {
    render(
      <ExpensesPage
        expenses={[]}
        incomeTransactions={[]}
        expenseCategories={[]}
        incomeCategories={[]}
        onOpenCategory={() => {}}
        onAddCategory={() => {}}
        onAddIncome={() => {}}
      />
    )
    expect(screen.getByText('My Spending')).toBeInTheDocument()
  })

  it('displays spending count', () => {
    render(
      <ExpensesPage
        expenses={[{ id: '1', amount: '100', category_id: '1', category: 'Food', description: 'Test', date: '2024-01-01' }]}
        incomeTransactions={[]}
        expenseCategories={[{ id: '1', name: 'Food', kind: 'expense', is_active: true, description: 'Food' }]}
        incomeCategories={[]}
        onOpenCategory={() => {}}
        onAddCategory={() => {}}
        onAddIncome={() => {}}
      />
    )
    expect(screen.getByText('Times You Spent')).toBeInTheDocument()
  })
})

describe('Modal', () => {
  it('renders with title and children', () => {
    render(
      <Modal title="Test Modal">
        <p>Modal content</p>
      </Modal>
    )
    expect(screen.getByText('Test Modal')).toBeInTheDocument()
    expect(screen.getByText('Modal content')).toBeInTheDocument()
  })

  it('renders with action buttons', () => {
    render(
      <Modal title="Test Modal" onClose={() => {}}>
        <button>Cancel</button>
        <button>Save</button>
      </Modal>
    )
    expect(screen.getByText('Cancel')).toBeInTheDocument()
    expect(screen.getByText('Save')).toBeInTheDocument()
  })
})

describe('NavItem', () => {
  it('renders with correct props', () => {
    render(
      <NavItem
        aria-label="Test navigation"
        icon={<svg><circle/></svg>}
        label="Test Page"
        active={true}
        onClick={() => {}}
      />
    )
    expect(screen.getByText('Test Page')).toBeInTheDocument()
  })

  it('renders without active state', () => {
    render(
      <NavItem
        aria-label="Test navigation 2"
        icon={<svg><circle/></svg>}
        label="Test Page 2"
        active={false}
        onClick={() => {}}
      />
    )
    expect(screen.getByText('Test Page 2')).toBeInTheDocument()
  })
})
