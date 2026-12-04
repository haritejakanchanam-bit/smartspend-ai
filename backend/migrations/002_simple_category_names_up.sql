-- Rename only seeded labels. Existing transaction rows retain their saved category links.
BEGIN;
UPDATE categories SET name='Food', updated_at=CURRENT_TIMESTAMP
WHERE is_default AND kind='expense' AND LOWER(name)='food & dining';
UPDATE categories SET name='Travel', updated_at=CURRENT_TIMESTAMP
WHERE is_default AND kind='expense' AND LOWER(name)='travel & transport';
UPDATE categories SET name='Home', updated_at=CURRENT_TIMESTAMP
WHERE is_default AND kind='expense' AND LOWER(name)='home & rent';
UPDATE categories SET name='Bills', updated_at=CURRENT_TIMESTAMP
WHERE is_default AND kind='expense' AND LOWER(name)='bills & utilities';
UPDATE categories SET name='Health', updated_at=CURRENT_TIMESTAMP
WHERE is_default AND kind='expense' AND LOWER(name)='health & medical';
UPDATE categories SET name='Investments', updated_at=CURRENT_TIMESTAMP
WHERE is_default AND kind='income' AND LOWER(name)='investment income';
UPDATE categories SET name='Gifts', updated_at=CURRENT_TIMESTAMP
WHERE is_default AND kind='income' AND LOWER(name)='gifts received';
COMMIT;
