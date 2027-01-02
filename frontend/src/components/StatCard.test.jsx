import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import StatCard from './StatCard.jsx'
import { Wallet } from 'lucide-react'

describe('StatCard', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('renders title and value', () => {
    render(
      <StatCard
        icon={<Wallet size={20} />}
        title="Test Title"
        value="₹10,000"
        subtitle="Test subtitle"
        variant="indigo"
        trend="This month"
        trendType="neutral"
      />
    )
    expect(screen.getByText('Test Title')).toBeInTheDocument()
    expect(screen.getByText('₹10,000')).toBeInTheDocument()
    expect(screen.getByText('Test subtitle')).toBeInTheDocument()
  })

  it('renders trend pill when trend provided', () => {
    render(
      <StatCard
        icon={<Wallet size={20} />}
        title="Test Title"
        value="₹10,000"
        subtitle="Test subtitle"
        variant="indigo"
        trend="This month"
        trendType="up"
      />
    )
    expect(screen.getByText((content) => content.includes('This month'))).toBeInTheDocument()
    expect(screen.getByText((content) => content.includes('↑'))).toBeInTheDocument()
  })

  it('renders down trend correctly', () => {
    render(
      <StatCard
        icon={<Wallet size={20} />}
        title="Test Title"
        value="₹10,000"
        subtitle="Test subtitle"
        variant="indigo"
        trend="This month"
        trendType="down"
      />
    )
    expect(screen.getByText((content) => content.includes('↓'))).toBeInTheDocument()
  })

  it('does not render trend when not provided', () => {
    render(
      <StatCard
        icon={<Wallet size={20} />}
        title="Test Title"
        value="₹10,000"
        subtitle="Test subtitle"
        variant="indigo"
      />
    )
    expect(screen.queryByText('↑')).not.toBeInTheDocument()
    expect(screen.queryByText('↓')).not.toBeInTheDocument()
    expect(screen.queryByText('•')).not.toBeInTheDocument()
  })

  it('applies correct variant classes', () => {
    const { container } = render(
      <StatCard
        icon={<Wallet size={20} />}
        title="Test Title"
        value="₹10,000"
        subtitle="Test subtitle"
        variant="emerald"
      />
    )
    const card = container.querySelector('.stat-card')
    expect(card).toHaveClass('stat-card-emerald')
  })
})