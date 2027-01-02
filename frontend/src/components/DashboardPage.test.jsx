import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import DashboardPage from './DashboardPage.jsx'

const mockProps = {
  userName: 'Test User',
  totalBalance: 50000,
  monthlyIncome: 100000,
  usingSavedIncomeSetting: false,
  totalSpent: 30000,
  savings: 20000,
  savingsRate: 20,
  expenses: [
    { id: 1, amount: 500, category: 'Food', description: 'Lunch', date: '2024-01-15' },
    { id: 2, amount: 1000, category: 'Travel', description: 'Bus fare', date: '2024-01-16' },
  ],
  categoryTotals: { Food: 500, Travel: 1000, Shopping: 0 },
  highestCategory: { category: 'Travel', amount: 1000 },
  savingsGoal: { name: 'Vacation', target: 50000, saved: 10000 },
  onAddExpense: vi.fn(),
  onEditExpense: vi.fn(),
  onDeleteExpense: vi.fn(),
  onEditGoal: vi.fn(),
  onOpenCategory: vi.fn(),
  expenseCategories: [
    { id: 1, name: 'Food', is_active: true },
    { id: 2, name: 'Travel', is_active: true },
  ],
}

describe('DashboardPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('renders welcome message with user name', () => {
    render(<DashboardPage {...mockProps} />)
    expect(screen.getByText('Good afternoon, Test User')).toBeInTheDocument()
  })

  it('renders financial summary stats', () => {
    render(<DashboardPage {...mockProps} />)
    expect(screen.getByText('Money After Spending')).toBeInTheDocument()
    expect(screen.getByText('Money Coming In')).toBeInTheDocument()
    expect(screen.getByText('Money Spent')).toBeInTheDocument()
    expect(screen.getByText('Money Left to Save')).toBeInTheDocument()
  })

  it('displays formatted currency values', () => {
    render(<DashboardPage {...mockProps} />)
    expect(screen.getByText('₹50,000')).toBeInTheDocument() // totalBalance
    expect(screen.getByText('₹1,00,000')).toBeInTheDocument() // monthlyIncome
    // totalSpent appears in multiple places, check stat card specifically
    const statValues = screen.getAllByText('₹30,000')
    expect(statValues.length).toBeGreaterThanOrEqual(2)
    expect(screen.getByText('₹20,000')).toBeInTheDocument() // savings
  })

  it('renders spending trend section', () => {
    render(<DashboardPage {...mockProps} />)
    expect(screen.getByText('Spending this month')).toBeInTheDocument()
    expect(screen.getByText('CASH FLOW')).toBeInTheDocument()
  })

  it('renders latest spending list', () => {
    render(<DashboardPage {...mockProps} />)
    expect(screen.getByText('Latest Spending')).toBeInTheDocument()
    expect(screen.getByText('Lunch')).toBeInTheDocument()
    expect(screen.getByText('Bus fare')).toBeInTheDocument()
  })

  it('renders spending overview donut chart', () => {
    render(<DashboardPage {...mockProps} />)
    expect(screen.getByText('Where Your Money Went')).toBeInTheDocument()
  })

  it('renders AI insight banner', () => {
    render(<DashboardPage {...mockProps} />)
    expect(screen.getByText('A QUICK TIP')).toBeInTheDocument()
    // The text has strong tags around category, check for the paragraph content
    const aiParagraph = screen.getByText(/You spent the most on/)
    expect(aiParagraph).toBeInTheDocument()
    expect(aiParagraph.textContent).toContain('Travel')
    expect(aiParagraph.textContent).toContain('₹1,000')
  })

  it('renders savings goal card', () => {
    render(<DashboardPage {...mockProps} />)
    expect(screen.getByText('Vacation')).toBeInTheDocument()
    expect(screen.getByText('₹10,000 saved')).toBeInTheDocument()
    expect(screen.getByText('20%')).toBeInTheDocument()
  })

  it('calls onAddExpense when Add Spending button clicked', () => {
    render(<DashboardPage {...mockProps} />)
    const addButton = screen.getByRole('button', { name: /Add Spending/i })
    fireEvent.click(addButton)
    expect(mockProps.onAddExpense).toHaveBeenCalled()
  })

  it('calls onEditGoal when Change Goal button clicked', () => {
    render(<DashboardPage {...mockProps} />)
    const editGoalButton = screen.getByRole('button', { name: /Change Goal/i })
    fireEvent.click(editGoalButton)
    expect(mockProps.onEditGoal).toHaveBeenCalled()
  })

  it('shows empty state when no expenses', () => {
    render(<DashboardPage {...mockProps} expenses={[]} />)
    expect(screen.getByText('Nothing added yet')).toBeInTheDocument()
  })

  it('shows AI tip for empty expenses', () => {
    render(<DashboardPage {...mockProps} expenses={[]} totalSpent={0} />)
    expect(screen.getByText('Add your first spending item to get a tip based on your own activity.')).toBeInTheDocument()
  })
})