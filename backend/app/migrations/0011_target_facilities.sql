-- Simulated healthcare-facility destination.
-- Existing application rows, including target.patients, are not updated or deleted.
-- Rows are scoped to one migration run. The business key is unique inside that run.
-- Named checks match the healthcare-facility v1 target contract.
-- The business-key uniqueness is a UNIQUE constraint, not a primary key, so a
-- null key is refused by facilities_facility_ref_required rather than an unnamed
-- not-null rule. The loader inserts rows. This migration does not load them.

CREATE TABLE target.facilities (
    migration_run_id text,
    facility_ref text,
    facility_name text,
    facility_type text,
    city text,
    postal_code text,
    phone_number text,
    licensed_on date,
    CONSTRAINT facilities_run_business_key UNIQUE (migration_run_id, facility_ref),
    CONSTRAINT facilities_migration_run_present CHECK (
        migration_run_id IS NOT NULL AND char_length(migration_run_id) >= 1
    ),
    CONSTRAINT facilities_facility_ref_required CHECK (facility_ref IS NOT NULL),
    CONSTRAINT facilities_facility_ref_length CHECK (
        char_length(facility_ref) BETWEEN 1 AND 64
    ),
    CONSTRAINT facilities_facility_name_required CHECK (facility_name IS NOT NULL),
    CONSTRAINT facilities_facility_name_length CHECK (
        char_length(facility_name) BETWEEN 1 AND 120
    ),
    CONSTRAINT facilities_facility_type_required CHECK (facility_type IS NOT NULL),
    CONSTRAINT facilities_facility_type_allowed CHECK (
        facility_type IN ('hospital', 'clinic', 'laboratory')
    ),
    CONSTRAINT facilities_city_length CHECK (
        city IS NULL OR char_length(city) BETWEEN 1 AND 80
    ),
    CONSTRAINT facilities_postal_code_length CHECK (
        postal_code IS NULL OR char_length(postal_code) BETWEEN 1 AND 16
    ),
    CONSTRAINT facilities_phone_number_length CHECK (
        phone_number IS NULL OR char_length(phone_number) BETWEEN 1 AND 32
    ),
    CONSTRAINT facilities_licensed_on_required CHECK (licensed_on IS NOT NULL)
);

COMMENT ON TABLE target.facilities IS
    'Simulated healthcare facilities for one migration run. The loader is the only inserter.';

COMMENT ON COLUMN target.facilities.migration_run_id IS
    'Run that owns this destination row. The same business key may exist on another run.';
