-- Restore the labels used before migration 002.
BEGIN;
UPDATE categories SET name='Food & Dining', updated_at=CURRENT_TIMESTAMP
WHERE is_default AND kind='expense' AND LOWER(name)='food';
UPDATE categories SET name='Travel & Transport', updated_at=CURRENT_TIMESTAMP
WHERE is_default AND kind='expense' AND LOWER(name)='travel';
UPDATE categories SET name='Home & Rent', updated_at=CURRENT_TIMESTAMP
WHERE is_default AND kind='expense' AND LOWER(name)='home';
UPDATE categories SET name='Bills & Utilities', updated_at=CURRENT_TIMESTAMP
WHERE is_default AND kind='expense' AND LOWER(name)='bills';
UPDATE categories SET name='Health & Medical', updated_at=CURRENT_TIMESTAMP
WHERE is_default AND kind='expense' AND LOWER(name)='health';
UPDATE categories SET name='Investment Income', updated_at=CURRENT_TIMESTAMP
WHERE is_default AND kind='income' AND LOWER(name)='investments';
UPDATE categories SET name='Gifts Received', updated_at=CURRENT_TIMESTAMP
WHERE is_default AND kind='income' AND LOWER(name)='gifts';
COMMIT;
