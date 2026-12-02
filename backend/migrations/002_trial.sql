CREATE TABLE cleaning_trials (
    id uuid PRIMARY KEY,
    run_id uuid NOT NULL UNIQUE REFERENCES runs(id),
    name text NOT NULL,
    draw_seed bigint NOT NULL,
    pairs jsonb NOT NULL CHECK (jsonb_typeof(pairs) = 'array'),
    unpaired_zone_ids jsonb NOT NULL CHECK (jsonb_typeof(unpaired_zone_ids) = 'array'),
    analysis jsonb NOT NULL,
    created_by uuid NOT NULL REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE trial_pair_readings (
    trial_id uuid NOT NULL REFERENCES cleaning_trials(id) ON DELETE CASCADE,
    pair_no integer NOT NULL CHECK (pair_no >= 1),
    side text NOT NULL CHECK (side IN ('legacy','new')),
    reading jsonb NOT NULL,
    executed_method text NOT NULL CHECK (executed_method IN ('legacy','new')),
    protocol_deviation boolean NOT NULL DEFAULT false,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (trial_id, pair_no, side)
);

CREATE TABLE trial_reading_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    trial_id uuid NOT NULL REFERENCES cleaning_trials(id) ON DELETE CASCADE,
    pair_no integer NOT NULL,
    side text NOT NULL CHECK (side IN ('legacy','new')),
    reading jsonb NOT NULL,
    assigned_method text NOT NULL CHECK (assigned_method IN ('legacy','new')),
    executed_method text NOT NULL CHECK (executed_method IN ('legacy','new')),
    is_correction boolean NOT NULL,
    actor_id uuid REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX trial_reading_events_trial ON trial_reading_events (trial_id, id);

CREATE TABLE rollout_orders (
    id uuid PRIMARY KEY,
    trial_id uuid NOT NULL REFERENCES cleaning_trials(id),
    zone_id text NOT NULL,
    board text NOT NULL,
    position integer NOT NULL,
    residue_profile text NOT NULL,
    state text NOT NULL DEFAULT 'issued' CHECK (state IN (
        'issued','started','new_finished','legacy_finishing','legacy_finished','cancelled'
    )),
    wipe_method text NOT NULL CHECK (wipe_method IN ('legacy','new')),
    evidence jsonb NOT NULL,
    issued_by uuid NOT NULL REFERENCES users(id),
    started_at timestamptz,
    finished_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (trial_id, zone_id)
);

CREATE INDEX rollout_orders_state ON rollout_orders (trial_id, state);

CREATE TABLE rollout_rechecks (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id uuid NOT NULL REFERENCES rollout_orders(id) ON DELETE CASCADE,
    residue_area_pct numeric NOT NULL CHECK (residue_area_pct BETWEEN 0 AND 100),
    note text NOT NULL DEFAULT '' CHECK (char_length(note) <= 600),
    actor_id uuid REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX rollout_rechecks_order ON rollout_rechecks (order_id, id);
