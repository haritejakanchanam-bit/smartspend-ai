-- Add a user-confirmed completeness gate before showing annual tax estimates.
ALTER TABLE tax_profiles
    ADD COLUMN IF NOT EXISTS income_data_complete BOOLEAN NOT NULL DEFAULT FALSE;
