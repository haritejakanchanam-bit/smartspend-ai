-- Allow RNOR profiles; the estimator will ask for professional review instead
-- of calculating cases with foreign-income scope rules it does not support.
ALTER TABLE tax_profiles
    DROP CONSTRAINT IF EXISTS tax_profiles_residency_check;

ALTER TABLE tax_profiles
    ADD CONSTRAINT tax_profiles_residency_check
    CHECK (residential_status IN ('resident', 'resident_not_ordinary', 'non_resident'));
