import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import ExpenseList from './ExpenseList.jsx'

const mockProps = {
  expenses: [
    { id: 1, amount: 500, category: 'Food', description: 'Lunch', date: '2024-01-15' },
    { id: 2, amount: 1000, category: 'Travel', description: 'Bus fare', date: '2024-01-16' },
  ],
  onEdit: vi.fn(),
  onDelete: vi.fn(),
  onAdd: vi.fn(),
}

describe('ExpenseList', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('renders expense items', () => {
    render(<ExpenseList {...mockProps} />)
    expect(screen.getByText('Lunch')).toBeInTheDocument()
    expect(screen.getByText('Bus fare')).toBeInTheDocument()
    expect(screen.getByText('Food')).toBeInTheDocument()
    expect(screen.getByText('Travel')).toBeInTheDocument()
  })

  it('displays formatted amounts', () => {
    render(<ExpenseList {...mockProps} />)
    // Amounts are shown with a minus prefix for expenses
    expect(screen.getByText('-₹500')).toBeInTheDocument()
    expect(screen.getByText('-₹1,000')).toBeInTheDocument()
  })

  it('shows edit and delete buttons for each expense', () => {
    render(<ExpenseList {...mockProps} />)
    const editButtons = screen.getAllByTitle('Edit')
    const deleteButtons = screen.getAllByTitle('Delete')
    expect(editButtons).toHaveLength(2)
    expect(deleteButtons).toHaveLength(2)
  })

  it('calls onEdit when edit button clicked', () => {
    render(<ExpenseList {...mockProps} />)
    const editButton = screen.getAllByTitle('Edit')[0]
    fireEvent.click(editButton)
    expect(mockProps.onEdit).toHaveBeenCalledWith(mockProps.expenses[0])
  })

  it('calls onDelete when delete button clicked', () => {
    render(<ExpenseList {...mockProps} />)
    const deleteButton = screen.getAllByTitle('Delete')[0]
    fireEvent.click(deleteButton)
    expect(mockProps.onDelete).toHaveBeenCalledWith(1)
  })

  it('renders empty state when no expenses', () => {
    render(<ExpenseList {...mockProps} expenses={[]} />)
    expect(screen.getByText('Nothing added yet')).toBeInTheDocument()
    expect(screen.getByText('Get started: 1) add money you received, 2) add something you spent, 3) look at your charts and tips.')).toBeInTheDocument()
  })

  it('shows Add Spending button in empty state when onAdd provided', () => {
    render(<ExpenseList {...mockProps} expenses={[]} />)
    const addButton = screen.getByRole('button', { name: /Add your first spending/i })
    expect(addButton).toBeInTheDocument()
  })

  it('calls onAdd when Add button clicked in empty state', () => {
    render(<ExpenseList {...mockProps} expenses={[]} />)
    const addButton = screen.getByRole('button', { name: /Add your first spending/i })
    fireEvent.click(addButton)
    expect(mockProps.onAdd).toHaveBeenCalled()
  })
})