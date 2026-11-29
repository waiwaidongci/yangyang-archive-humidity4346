-- Downstream work claiming for the desiccant exchange team.
--
-- Observation batches form lineages.  A late correction appends a new dataset
-- version to the same lineage and enqueues a whole-batch refit.  A successful
-- refit becomes a lineage version; an approved (hence eligible) version
-- publishes the groups that handlers claim work from.

ALTER TABLE users DROP CONSTRAINT IF EXISTS users_role_check;
ALTER TABLE users ADD CONSTRAINT users_role_check
    CHECK (role IN ('analyst','reviewer','reader','handler'));

ALTER TABLE datasets ADD COLUMN IF NOT EXISTS lineage_id uuid;
ALTER TABLE datasets ADD COLUMN IF NOT EXISTS version integer NOT NULL DEFAULT 1;
UPDATE datasets SET lineage_id = id WHERE lineage_id IS NULL;
ALTER TABLE datasets ALTER COLUMN lineage_id SET NOT NULL;
ALTER TABLE datasets ADD CONSTRAINT datasets_lineage_fk
    FOREIGN KEY (lineage_id) REFERENCES datasets(id);
ALTER TABLE datasets ADD CONSTRAINT datasets_lineage_version_key
    UNIQUE (lineage_id, version);
CREATE INDEX IF NOT EXISTS datasets_lineage ON datasets (lineage_id, version DESC);

-- One computation result per successful refit.  ``ordinal`` orders results for
-- a lineage; ``dataset_version`` identifies the input snapshot it used so a
-- stale refit that finishes late can be recognised.  ``group_map`` and
-- ``assignments`` carry the one-to-one alignment against the labels handlers
-- already know.
CREATE TABLE lineage_versions (
    id uuid PRIMARY KEY,
    lineage_id uuid NOT NULL REFERENCES datasets(id),
    dataset_id uuid NOT NULL REFERENCES datasets(id),
    run_id uuid NOT NULL UNIQUE REFERENCES runs(id),
    ordinal integer NOT NULL CHECK (ordinal >= 1),
    dataset_version integer NOT NULL CHECK (dataset_version >= 1),
    state text NOT NULL DEFAULT 'pending'
        CHECK (state IN ('pending','approved','rejected','superseded')),
    metrics jsonb,
    eligible boolean NOT NULL DEFAULT false,
    group_map jsonb,
    groups jsonb,
    assignments jsonb NOT NULL DEFAULT '[]'::jsonb,
    effective_at timestamptz,
    approved_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (lineage_id, ordinal)
);
CREATE INDEX lineage_versions_current ON lineage_versions (lineage_id, state, ordinal DESC);
CREATE INDEX lineage_versions_dataset ON lineage_versions (dataset_id);

-- Late corrections applied to the batch.  Each one produces a new dataset
-- version and refit run.
CREATE TABLE corrections (
    id uuid PRIMARY KEY,
    lineage_id uuid NOT NULL REFERENCES datasets(id),
    dataset_id uuid NOT NULL REFERENCES datasets(id),
    row_id text NOT NULL,
    values jsonb NOT NULL,
    note text NOT NULL,
    created_by uuid NOT NULL REFERENCES users(id),
    refit_dataset_id uuid REFERENCES datasets(id),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX corrections_lineage ON corrections (lineage_id, created_at DESC);

-- The claimable board.  ``group_label`` is the *published* group a handler
-- works against; ``published_version_id`` is the approved version that supplied
-- it.  ``state`` moves available -> claimed -> completed, with withdrawn used
-- while a refit is pending and this specimen's grouping is in doubt.
CREATE TABLE specimens (
    lineage_id uuid NOT NULL REFERENCES datasets(id),
    specimen_id text NOT NULL,
    published_version_id uuid REFERENCES lineage_versions(id),
    group_label integer NOT NULL,
    low_confidence boolean NOT NULL DEFAULT false,
    state text NOT NULL DEFAULT 'available'
        CHECK (state IN ('available','claimed','completed','withdrawn')),
    recheck boolean NOT NULL DEFAULT false,
    recheck_version_id uuid REFERENCES lineage_versions(id),
    active_claim_id uuid,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (lineage_id, specimen_id)
);
CREATE INDEX specimens_board ON specimens (lineage_id, state, group_label);

-- While a refit awaits review, this overlay records the aligned grouping the
-- refit proposes.  ``changed`` is true when the specimen's group differs from
-- the published one (a label swap is not a change) or when it turns
-- low-confidence.  At most one refit is pending per lineage, so the primary
-- key is the specimen.
CREATE TABLE specimen_candidates (
    lineage_id uuid NOT NULL,
    specimen_id text NOT NULL,
    version_id uuid NOT NULL REFERENCES lineage_versions(id),
    candidate_group integer NOT NULL,
    candidate_low_confidence boolean NOT NULL,
    changed boolean NOT NULL,
    PRIMARY KEY (lineage_id, specimen_id),
    FOREIGN KEY (lineage_id, specimen_id) REFERENCES specimens(lineage_id, specimen_id)
);
CREATE INDEX specimen_candidates_version ON specimen_candidates (version_id);

CREATE TABLE work_claims (
    id uuid PRIMARY KEY,
    lineage_id uuid NOT NULL,
    specimen_id text NOT NULL,
    version_id uuid NOT NULL REFERENCES lineage_versions(id),
    handler_id uuid NOT NULL REFERENCES users(id),
    state text NOT NULL DEFAULT 'active'
        CHECK (state IN ('active','completed','withdrawn')),
    specimen_no text,
    completion_key text,
    claimed_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz,
    withdrawn_at timestamptz,
    withdrawn_by_version uuid REFERENCES lineage_versions(id),
    effective_at timestamptz,
    UNIQUE (handler_id, completion_key),
    FOREIGN KEY (lineage_id, specimen_id) REFERENCES specimens(lineage_id, specimen_id)
);
-- Only one handler can hold a given specimen at a time.
CREATE UNIQUE INDEX work_claims_active ON work_claims (lineage_id, specimen_id)
    WHERE state = 'active';
CREATE INDEX work_claims_handler ON work_claims (handler_id, claimed_at DESC);
CREATE INDEX work_claims_specimen ON work_claims (lineage_id, specimen_id, claimed_at DESC);
