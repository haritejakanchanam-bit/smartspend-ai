import { describe, it, expect } from 'vitest'

describe('Form validation', () => {
  describe('Amount validation', () => {
    const validateAmount = (value) => {
      const amountText = String(value).trim()
      if (!/^\d+(\.\d{1,2})?$/.test(amountText) || !Number.isFinite(Number(amountText)) || Number(amountText) <= 0) {
        return 'Enter an amount above zero, with no more than two digits after the decimal point.'
      }
      return null
    }

    it('accepts valid positive integer', () => {
      expect(validateAmount('100')).toBeNull()
    })

    it('accepts valid decimal with 1 digit', () => {
      expect(validateAmount('100.5')).toBeNull()
    })

    it('accepts valid decimal with 2 digits', () => {
      expect(validateAmount('100.50')).toBeNull()
    })

    it('rejects zero', () => {
      expect(validateAmount('0')).toBe('Enter an amount above zero, with no more than two digits after the decimal point.')
    })

    it('rejects negative numbers', () => {
      expect(validateAmount('-50')).toBe('Enter an amount above zero, with no more than two digits after the decimal point.')
    })

    it('rejects more than 2 decimal places', () => {
      expect(validateAmount('100.123')).toBe('Enter an amount above zero, with no more than two digits after the decimal point.')
    })

    it('rejects non-numeric input', () => {
      expect(validateAmount('abc')).toBe('Enter an amount above zero, with no more than two digits after the decimal point.')
    })

    it('rejects empty string', () => {
      expect(validateAmount('')).toBe('Enter an amount above zero, with no more than two digits after the decimal point.')
    })
  })

  describe('Description validation', () => {
    const validateDescription = (value) => {
      if (!value.trim()) {
        return 'Add a short note, like lunch or bus fare.'
      }
      return null
    }

    it('accepts non-empty description', () => {
      expect(validateDescription('Lunch')).toBeNull()
    })

    it('rejects empty string', () => {
      expect(validateDescription('')).toBe('Add a short note, like lunch or bus fare.')
    })

    it('rejects whitespace only', () => {
      expect(validateDescription('   ')).toBe('Add a short note, like lunch or bus fare.')
    })
  })

  describe('Date validation', () => {
    const validateDate = (value) => {
      if (!value) {
        return 'Choose the day you spent this money.'
      }
      const selectedDate = new Date(`${value}T12:00:00`)
      if (Number.isNaN(selectedDate.getTime())) {
        return 'That date does not look right. Please choose another.'
      }
      return null
    }

    it('accepts valid date', () => {
      expect(validateDate('2024-01-15')).toBeNull()
    })

    it('rejects empty date', () => {
      expect(validateDate('')).toBe('Choose the day you spent this money.')
    })

    it('rejects invalid date', () => {
      expect(validateDate('invalid')).toBe('That date does not look right. Please choose another.')
    })

    it('rejects malformed date', () => {
      expect(validateDate('2024-13-45')).toBe('That date does not look right. Please choose another.')
    })
  })

  describe('Category validation', () => {
    const validateCategory = (value) => {
      if (!value) {
        return 'Choose a category before saving.'
      }
      return null
    }

    it('accepts valid category', () => {
      expect(validateCategory('1')).toBeNull()
    })

    it('rejects empty category', () => {
      expect(validateCategory('')).toBe('Choose a category before saving.')
    })

    it('rejects null category', () => {
      expect(validateCategory(null)).toBe('Choose a category before saving.')
    })
  })

  describe('Email validation', () => {
    const validateEmail = (value) => {
      const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/
      if (!emailRegex.test(value)) {
        return 'Enter a valid email address.'
      }
      return null
    }

    it('accepts valid email', () => {
      expect(validateEmail('test@example.com')).toBeNull()
    })

    it('rejects invalid email', () => {
      expect(validateEmail('invalid')).toBe('Enter a valid email address.')
    })

    it('rejects email without domain', () => {
      expect(validateEmail('test@')).toBe('Enter a valid email address.')
    })
  })

  describe('Password validation', () => {
    const validatePassword = (value, minLength = 8) => {
      if (!value || value.length < minLength) {
        return `Password must be at least ${minLength} characters.`
      }
      return null
    }

    it('accepts valid password', () => {
      expect(validatePassword('password123')).toBeNull()
    })

    it('rejects short password', () => {
      expect(validatePassword('short')).toBe('Password must be at least 8 characters.')
    })

    it('rejects empty password', () => {
      expect(validatePassword('')).toBe('Password must be at least 8 characters.')
    })
  })
})