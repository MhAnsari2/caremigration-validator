-- Simulated patient-demographics destination.
-- Existing application rows are not updated or deleted.
-- Rows are scoped to one migration run. The business key is unique inside that run.
-- Named checks match the patient-demographics v1 target contract.
-- The business-key uniqueness is a UNIQUE constraint, not a primary key, so a
-- null key is refused by patients_patient_ref_required rather than an unnamed
-- not-null rule. The loader inserts rows. This migration does not load them.

CREATE TABLE target.patients (
    migration_run_id text,
    patient_ref text,
    family_name text,
    given_name text,
    middle_name text,
    date_of_birth date,
    administrative_sex text,
    postal_code text,
    city text,
    phone_number text,
    CONSTRAINT patients_run_business_key UNIQUE (migration_run_id, patient_ref),
    CONSTRAINT patients_migration_run_present CHECK (
        migration_run_id IS NOT NULL AND char_length(migration_run_id) >= 1
    ),
    CONSTRAINT patients_patient_ref_required CHECK (patient_ref IS NOT NULL),
    CONSTRAINT patients_patient_ref_length CHECK (
        char_length(patient_ref) BETWEEN 1 AND 64
    ),
    CONSTRAINT patients_family_name_required CHECK (family_name IS NOT NULL),
    CONSTRAINT patients_family_name_length CHECK (
        char_length(family_name) BETWEEN 1 AND 80
    ),
    CONSTRAINT patients_given_name_required CHECK (given_name IS NOT NULL),
    CONSTRAINT patients_given_name_length CHECK (
        char_length(given_name) BETWEEN 1 AND 40
    ),
    CONSTRAINT patients_middle_name_length CHECK (
        middle_name IS NULL OR char_length(middle_name) BETWEEN 1 AND 40
    ),
    CONSTRAINT patients_date_of_birth_required CHECK (date_of_birth IS NOT NULL),
    CONSTRAINT patients_administrative_sex_required CHECK (
        administrative_sex IS NOT NULL
    ),
    CONSTRAINT patients_administrative_sex_allowed CHECK (
        administrative_sex IN ('F', 'M', 'U')
    ),
    CONSTRAINT patients_postal_code_length CHECK (
        postal_code IS NULL OR char_length(postal_code) BETWEEN 1 AND 16
    ),
    CONSTRAINT patients_city_length CHECK (
        city IS NULL OR char_length(city) BETWEEN 1 AND 80
    ),
    CONSTRAINT patients_phone_number_length CHECK (
        phone_number IS NULL OR char_length(phone_number) BETWEEN 1 AND 32
    )
);

COMMENT ON TABLE target.patients IS
    'Simulated patient demographics for one migration run. The loader is the only inserter.';

COMMENT ON COLUMN target.patients.migration_run_id IS
    'Run that owns this destination row. The same business key may exist on another run.';
