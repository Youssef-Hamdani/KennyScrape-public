PRAGMA foreign_keys = ON;

BEGIN TRANSACTION;

-- ============================================================
-- SCRAPYARD INTELLIGENCE DATABASE
-- Version: 1
-- Philosophy:
-- Raw observations first.
-- Derived intelligence second.
-- ============================================================

PRAGMA user_version = 1;

-- ============================================================
-- BRANCH / YARD STRUCTURE
-- ============================================================

CREATE TABLE IF NOT EXISTS branches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    source_branch_id TEXT UNIQUE,
    name TEXT NOT NULL UNIQUE,
    city TEXT,
    province TEXT,
    address TEXT,

    latitude REAL,
    longitude REAL,

    notes TEXT,

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- ============================================================
-- SCRAPE RUNS / INVENTORY SNAPSHOTS
-- ============================================================


CREATE TABLE IF NOT EXISTS scrape_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    source TEXT NOT NULL DEFAULT 'kenny',
    config_json TEXT,
    started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at TEXT,

    success INTEGER NOT NULL DEFAULT 0 CHECK (success IN (0, 1)),

    vehicles_found INTEGER DEFAULT 0,
    new_vehicles_found INTEGER DEFAULT 0,
    updated_vehicles_found INTEGER DEFAULT 0,

    error_message TEXT,
    raw_summary TEXT
);


CREATE TABLE IF NOT EXISTS scrape_run_branches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    scrape_run_id INTEGER NOT NULL,
    branch_id INTEGER NOT NULL,
    search_url TEXT,

    started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at TEXT,

    success INTEGER NOT NULL DEFAULT 0 CHECK (success IN (0,1)),

    vehicles_found INTEGER DEFAULT 0,
    new_vehicles_found INTEGER DEFAULT 0,
    updated_vehicles_found INTEGER DEFAULT 0,

    error_message TEXT,
    raw_summary TEXT,

    FOREIGN KEY (scrape_run_id) REFERENCES scrape_runs(id) ON DELETE CASCADE,
    FOREIGN KEY (branch_id) REFERENCES branches(id) ON DELETE CASCADE,

    UNIQUE (scrape_run_id, branch_id)
);



CREATE TABLE IF NOT EXISTS vehicles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    branch_id INTEGER,

    vin TEXT UNIQUE,
    year INTEGER,
    make TEXT,
    model TEXT,
    trim TEXT,
    generation TEXT,
    platform TEXT,

    kenny_vehicle_id TEXT UNIQUE,
    vehicle_url TEXT,

    date_added TEXT,
    first_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_seen_at TEXT,
    vin_decoded_at TEXT,
    last_researched_at TEXT,

    research_fingerprint TEXT,
    base_vehicle_signature TEXT,

    inventory_status TEXT NOT NULL DEFAULT 'available'
        CHECK (inventory_status IN ('available', 'removed', 'unknown')),


    engine_size TEXT,
    driveline TEXT,
    style TEXT,
    exterior_colour TEXT,
    body_type TEXT,
    stock_number TEXT,

    damage_notes TEXT,
    notes TEXT,

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (branch_id) REFERENCES branches(id)
);

CREATE TABLE IF NOT EXISTS vehicle_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    scrape_run_branch_id INTEGER NOT NULL,
    vehicle_id INTEGER NOT NULL,

    captured_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    source_url TEXT,

    is_available INTEGER NOT NULL DEFAULT 1 CHECK (is_available IN (0, 1)),
    is_new_tagged INTEGER NOT NULL DEFAULT 0 CHECK (is_new_tagged IN (0, 1)),

    raw_make TEXT,
    raw_model TEXT,
    raw_year TEXT,
    raw_branch TEXT,
    raw_vin TEXT,

    raw_payload TEXT,

    FOREIGN KEY (scrape_run_branch_id) REFERENCES scrape_run_branches(id) ON DELETE CASCADE,
    FOREIGN KEY (vehicle_id) REFERENCES vehicles(id) ON DELETE CASCADE,

    UNIQUE (scrape_run_branch_id, vehicle_id)
);

CREATE TABLE IF NOT EXISTS vehicle_images (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    vehicle_id INTEGER NOT NULL,

    image_url TEXT NOT NULL,
    local_path TEXT,

    image_type TEXT,
    damage_zone TEXT,

    captured_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (vehicle_id) REFERENCES vehicles(id) ON DELETE CASCADE,

    UNIQUE (vehicle_id, image_url)
);

CREATE TABLE IF NOT EXISTS vehicle_damage_zones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    vehicle_id INTEGER NOT NULL,
    image_id INTEGER,

    zone TEXT NOT NULL,
    severity INTEGER CHECK (severity BETWEEN 1 AND 10),

    source TEXT,
    notes TEXT,

    observed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (vehicle_id) REFERENCES vehicles(id) ON DELETE CASCADE,
    FOREIGN KEY (image_id) REFERENCES vehicle_images(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS vehicle_options (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    vehicle_id INTEGER NOT NULL,

    option_name TEXT NOT NULL,
    option_value TEXT,

    confidence REAL CHECK (confidence >= 0 AND confidence <= 1),
    source TEXT,

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (vehicle_id) REFERENCES vehicles(id) ON DELETE CASCADE,

    UNIQUE (vehicle_id, option_name, option_value)
);

-- ============================================================
-- PART DEFINITIONS
-- ============================================================

CREATE TABLE IF NOT EXISTS part_categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    parent_category_id INTEGER,

    name TEXT NOT NULL UNIQUE,

    default_relevance TEXT NOT NULL DEFAULT 'unknown'
        CHECK (default_relevance IN ('high', 'medium', 'low', 'irrelevant', 'unknown')),

    default_pull_difficulty INTEGER CHECK (default_pull_difficulty BETWEEN 1 AND 5),
    default_storage_difficulty INTEGER CHECK (default_storage_difficulty BETWEEN 1 AND 5),
    default_shipping_difficulty INTEGER CHECK (default_shipping_difficulty BETWEEN 1 AND 5),

    notes TEXT,

    FOREIGN KEY (parent_category_id) REFERENCES part_categories(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS part_definitions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    category_id INTEGER,

    default_position_hint TEXT DEFAULT 'unknown',
    name_en TEXT NOT NULL,
    name_fr TEXT,

    default_relevance TEXT NOT NULL DEFAULT 'unknown'
        CHECK (default_relevance IN ('jackpot', 'high', 'medium', 'low', 'irrelevant', 'unknown')),

    default_ignore_reason TEXT,

    default_estimated_pull_time_seconds INTEGER,
    default_pull_difficulty INTEGER CHECK (default_pull_difficulty BETWEEN 1 AND 10),
    default_storage_difficulty INTEGER CHECK (default_storage_difficulty BETWEEN 1 AND 10),
    default_shipping_difficulty INTEGER CHECK (default_shipping_difficulty BETWEEN 1 AND 10),

    notes TEXT,

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (category_id) REFERENCES part_categories(id) ON DELETE SET NULL,

    UNIQUE (category_id, name_en)
);

CREATE TABLE IF NOT EXISTS part_aliases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    part_id INTEGER NOT NULL,

    alias TEXT NOT NULL,
    language TEXT,
    source TEXT,

    FOREIGN KEY (part_id) REFERENCES part_definitions(id) ON DELETE CASCADE,

    UNIQUE (part_id, alias, source)
);

-- Generic fitment / compatibility rules.
-- Example:
-- part_id = Civic coupe tail light
-- make = Honda
-- model = Civic
-- year_start = 2012
-- year_end = 2015
CREATE TABLE IF NOT EXISTS part_vehicle_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    part_id INTEGER NOT NULL,

    make TEXT,
    model TEXT,
    year_start INTEGER,
    year_end INTEGER,

    oem_part_number TEXT,
    position TEXT,
    body_style TEXT,
    drivetrain TEXT,
    option_pattern TEXT,

    trim_pattern TEXT,
    engine_pattern TEXT,
    transmission_pattern TEXT,

    rule_type TEXT NOT NULL DEFAULT 'fits'
        CHECK (rule_type IN ('fits', 'does_not_fit', 'maybe', 'requires_option')),

    confidence REAL CHECK (confidence >= 0 AND confidence <= 1),

    source TEXT,
    notes TEXT,

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (part_id) REFERENCES part_definitions(id) ON DELETE CASCADE
);

-- ============================================================
-- VEHICLE PART INSTANCE
-- Core table.
-- Means: this part type exists/priced on this specific vehicle.
-- ============================================================

CREATE TABLE IF NOT EXISTS vehicle_parts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    vehicle_id INTEGER NOT NULL,
    part_id INTEGER NOT NULL,

    -- Allows left/right/front/rear/etc without needing a separate part definition every time.
    actual_position TEXT DEFAULT 'unknown',
    
    availability_status TEXT NOT NULL DEFAULT 'unknown'
            CHECK (availability_status IN ('unknown','seen','missing','damaged','pulled','not_applicable','ignored')),



    kenny_price REAL,
    core_price REAL DEFAULT 0,
    currency TEXT NOT NULL DEFAULT 'CAD',

    relevance_override TEXT
        CHECK (relevance_override IN ('jackpot', 'high', 'medium', 'low', 'irrelevant', 'unknown')),

    relevance_reason TEXT,

    estimated_pull_time_seconds INTEGER,
    estimated_pull_difficulty INTEGER CHECK (estimated_pull_difficulty BETWEEN 1 AND 10),

    latest_estimated_resale_price REAL,
    latest_estimated_shipping_cost REAL,
    latest_estimated_platform_fees REAL,
    latest_estimated_net_profit REAL,

    profit_confidence REAL CHECK (profit_confidence >= 0 AND profit_confidence <= 1),
    pricing_reason TEXT,

    notes TEXT,

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (vehicle_id) REFERENCES vehicles(id) ON DELETE CASCADE,
    FOREIGN KEY (part_id) REFERENCES part_definitions(id) ON DELETE CASCADE,

    UNIQUE (vehicle_id, part_id, actual_position)
);

-- ============================================================
-- MARKET DATA: RAW COMPS + DERIVED PRICE ESTIMATES
-- ============================================================

CREATE TABLE IF NOT EXISTS market_comps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    part_id INTEGER NOT NULL,
    vehicle_part_id INTEGER,

    oem_part_number TEXT,
    search_query TEXT NOT NULL,

    platform TEXT NOT NULL
        CHECK (platform IN ('ubuyfirst', 'ebay', 'facebook_marketplace', 'kijiji', 'local', 'manual', 'other')),

    source_method TEXT,

    is_sold_comp INTEGER NOT NULL DEFAULT 1 CHECK (is_sold_comp IN (0, 1)),

    title TEXT,
    url TEXT,

    sold_price REAL,
    asking_price REAL,
    shipping_price REAL DEFAULT 0,
    currency TEXT DEFAULT 'CAD',

    sold_date TEXT,
    condition TEXT,

    scraped_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    raw_payload TEXT,

    FOREIGN KEY (part_id) REFERENCES part_definitions(id) ON DELETE CASCADE,
    FOREIGN KEY (vehicle_part_id) REFERENCES vehicle_parts(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS price_estimates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    vehicle_part_id INTEGER NOT NULL,
    part_id INTEGER NOT NULL,

    oem_part_number TEXT,

    estimated_resale_price REAL,
    estimated_shipping_cost REAL DEFAULT 0,
    estimated_platform_fees REAL DEFAULT 0,
    estimated_net_profit REAL,

    confidence REAL CHECK (confidence >= 0 AND confidence <= 1),

    source_method TEXT,
    sample_size INTEGER DEFAULT 0,

    pricing_reason TEXT,

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (vehicle_part_id) REFERENCES vehicle_parts(id) ON DELETE CASCADE,
    FOREIGN KEY (part_id) REFERENCES part_definitions(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS price_estimate_comps (
    price_estimate_id INTEGER NOT NULL,
    market_comp_id INTEGER NOT NULL,

    weight REAL DEFAULT 1,

    PRIMARY KEY (price_estimate_id, market_comp_id),

    FOREIGN KEY (price_estimate_id) REFERENCES price_estimates(id) ON DELETE CASCADE,
    FOREIGN KEY (market_comp_id) REFERENCES market_comps(id) ON DELETE CASCADE
);

-- ============================================================
-- AGENT / OPPORTUNITY LAYER
-- ============================================================

CREATE TABLE IF NOT EXISTS agent_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    run_type TEXT NOT NULL
        CHECK (run_type IN ('daily_inventory_rank', 'vehicle_analysis', 'part_analysis', 'manual_test', 'other')),

    model TEXT,
    prompt_version TEXT,

    started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at TEXT,

    success INTEGER NOT NULL DEFAULT 0 CHECK (success IN (0, 1)),

    input_summary TEXT,
    result_summary TEXT,
    result_json TEXT,

    error_message TEXT
);

CREATE TABLE IF NOT EXISTS opportunities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    vehicle_part_id INTEGER NOT NULL,
    vehicle_id INTEGER,
    price_estimate_id INTEGER,
    agent_run_id INTEGER,
    part_name TEXT,
    score REAL,
    reason TEXT,
    market_summary_json TEXT,
    triage_trace_json TEXT,
    market_trace_json TEXT,
    scoring_trace_json TEXT,
    opportunity_lane TEXT,
    opportunity_type TEXT,
    evidence_status TEXT,
    what_to_verify_in_yard TEXT,
    data_to_collect TEXT,

    source TEXT NOT NULL
        CHECK (source IN ('manual', 'ubuyfirst', 'ebay', 'marketplace', 'ai', 'historical', 'inferred')),

    -- Distinguishes real rows from test/seed/demo rows for operator-app filtering.
    -- 'source' above records provenance (ai/manual/ebay/...); this records data origin.
    data_origin TEXT NOT NULL DEFAULT 'pipeline'
        CHECK (data_origin IN ('pipeline', 'operator', 'seed', 'test', 'smoke', 'demo', 'agent_simulated')),

    status TEXT NOT NULL DEFAULT 'candidate'
        CHECK (status IN ('candidate', 'skipped', 'attempted', 'pulled', 'sold', 'failed', 'expired')),

    estimated_net_profit REAL,
    confidence REAL CHECK (confidence >= 0 AND confidence <= 1),
    urgency_score REAL CHECK (urgency_score >= 0 AND urgency_score <= 1),
    operator_status TEXT NOT NULL DEFAULT 'open'
        CHECK (operator_status IN ('open', 'planned', 'checked', 'pulled', 'skipped', 'closed')),
    operator_status_updated_at TEXT,
    operator_notes TEXT,

    reasoning TEXT,
    failure_reason TEXT,

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    resolved_at TEXT,

    FOREIGN KEY (vehicle_id) REFERENCES vehicles(id) ON DELETE SET NULL,
    FOREIGN KEY (vehicle_part_id) REFERENCES vehicle_parts(id) ON DELETE CASCADE,
    FOREIGN KEY (price_estimate_id) REFERENCES price_estimates(id) ON DELETE SET NULL,
    FOREIGN KEY (agent_run_id) REFERENCES agent_runs(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS field_feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    opportunity_id INTEGER,
    vehicle_id INTEGER NOT NULL,
    vehicle_part_id INTEGER,
    part_fingerprint TEXT,
    vehicle_fingerprint TEXT,
    branch_id INTEGER,
    part_name TEXT,
    source TEXT NOT NULL DEFAULT 'operator'
        CHECK (source IN ('operator', 'seed', 'test', 'import', 'agent_simulated')),

    checked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    outcome TEXT NOT NULL
        CHECK (outcome IN (
            'found',
            'missing',
            'damaged',
            'pulled',
            'skipped',
            'not_worth_pull',
            'sold_already',
            'unknown'
        )),

    pull_difficulty INTEGER
        CHECK (pull_difficulty IS NULL OR (pull_difficulty >= 1 AND pull_difficulty <= 10)),

    time_to_find_minutes REAL,
    time_to_pull_minutes REAL,

    tools_needed_json TEXT,
    condition_notes TEXT,
    operator_notes TEXT,
    photos_json TEXT,
    agent_assumption_json TEXT,
    human_feedback_json TEXT,

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (opportunity_id) REFERENCES opportunities(id) ON DELETE SET NULL,
    FOREIGN KEY (vehicle_id) REFERENCES vehicles(id) ON DELETE CASCADE,
    FOREIGN KEY (vehicle_part_id) REFERENCES vehicle_parts(id) ON DELETE SET NULL,
    FOREIGN KEY (branch_id) REFERENCES branches(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS opportunity_failures (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    opportunity_id INTEGER,
    vehicle_id INTEGER,
    vehicle_part_id INTEGER,
    part_fingerprint TEXT,
    vehicle_fingerprint TEXT,
    branch_id INTEGER,
    source TEXT NOT NULL DEFAULT 'operator'
        CHECK (source IN ('operator', 'seed', 'test', 'import', 'agent_simulated')),

    failure_type TEXT NOT NULL
        CHECK (failure_type IN (
            'market_false_positive',
            'part_missing',
            'damaged',
            'vin_locked',
            'too_hard_to_remove',
            'shipping_too_expensive',
            'wrong_part_match',
            'low_real_demand',
            'price_wrong',
            'missing_module',
            'unknown'
        )),

    wrong_assumption TEXT,
    actual_result TEXT NOT NULL,
    avoid_next_time_rule TEXT,

    severity INTEGER NOT NULL DEFAULT 5
        CHECK (severity >= 1 AND severity <= 10),

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (opportunity_id) REFERENCES opportunities(id) ON DELETE SET NULL,
    FOREIGN KEY (vehicle_id) REFERENCES vehicles(id) ON DELETE SET NULL,
    FOREIGN KEY (vehicle_part_id) REFERENCES vehicle_parts(id) ON DELETE SET NULL,
    FOREIGN KEY (branch_id) REFERENCES branches(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS operator_trips (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    branch_id INTEGER,
    started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    ended_at TEXT,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'completed', 'cancelled')),
    entry_fee REAL,
    gas_cost REAL,
    notes TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (branch_id) REFERENCES branches(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS operator_trip_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    trip_id INTEGER NOT NULL,
    opportunity_id INTEGER NOT NULL,
    vehicle_id INTEGER,
    vehicle_part_id INTEGER,
    status TEXT NOT NULL DEFAULT 'planned'
        CHECK (status IN ('planned', 'checked', 'pulled', 'skipped', 'closed')),
    added_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT,

    FOREIGN KEY (trip_id) REFERENCES operator_trips(id) ON DELETE CASCADE,
    FOREIGN KEY (opportunity_id) REFERENCES opportunities(id) ON DELETE CASCADE,
    FOREIGN KEY (vehicle_id) REFERENCES vehicles(id) ON DELETE SET NULL,
    FOREIGN KEY (vehicle_part_id) REFERENCES vehicle_parts(id) ON DELETE SET NULL,

    UNIQUE (trip_id, opportunity_id)
);

CREATE TABLE IF NOT EXISTS market_research_queue_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    vehicle_id INTEGER NOT NULL,
    opportunity_id INTEGER,
    vehicle_part_id INTEGER NOT NULL,
    part_name TEXT NOT NULL,
    request_kind TEXT NOT NULL
        CHECK (request_kind IN ('discovery_opportunity', 'vehicle_part')),
    status TEXT NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'researching', 'completed', 'failed')),
    result_opportunity_id INTEGER,
    result_evidence_status TEXT,
    result_message TEXT,
    error_message TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    started_at TEXT,
    finished_at TEXT,

    FOREIGN KEY (vehicle_id) REFERENCES vehicles(id) ON DELETE CASCADE,
    FOREIGN KEY (opportunity_id) REFERENCES opportunities(id) ON DELETE CASCADE,
    FOREIGN KEY (vehicle_part_id) REFERENCES vehicle_parts(id) ON DELETE CASCADE,
    FOREIGN KEY (result_opportunity_id) REFERENCES opportunities(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_market_research_queue_items_vehicle_id
ON market_research_queue_items(vehicle_id);

CREATE INDEX IF NOT EXISTS idx_market_research_queue_items_status
ON market_research_queue_items(status);

CREATE INDEX IF NOT EXISTS idx_market_research_queue_items_opportunity_id
ON market_research_queue_items(opportunity_id);

CREATE INDEX IF NOT EXISTS idx_market_research_queue_items_vehicle_part_id
ON market_research_queue_items(vehicle_part_id);

-- ============================================================
-- FIELD OPERATIONS
-- ============================================================

CREATE TABLE IF NOT EXISTS visits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    visit_started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    visit_ended_at TEXT,

    gas_cost REAL DEFAULT 0,
    other_costs REAL DEFAULT 0,

    weather TEXT,
    season TEXT,

    notes TEXT
);

CREATE TABLE IF NOT EXISTS visit_branches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    visit_id INTEGER NOT NULL,
    branch_id INTEGER NOT NULL,

    arrived_at TEXT,
    left_at TEXT,

    entry_fee REAL DEFAULT 0,

    traffic_level TEXT DEFAULT 'unknown'
        CHECK (traffic_level IN ('low', 'medium', 'high', 'unknown')),

    notes TEXT,

    FOREIGN KEY (visit_id) REFERENCES visits(id) ON DELETE CASCADE,
    FOREIGN KEY (branch_id) REFERENCES branches(id) ON DELETE CASCADE,

    UNIQUE (visit_id, branch_id)
);

-- vehicle_scans: replace visit_id with visit_branch_id
CREATE TABLE IF NOT EXISTS vehicle_scans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    visit_branch_id INTEGER NOT NULL,
    vehicle_id INTEGER,

    scanned_vin TEXT,
    scan_method TEXT
        CHECK (scan_method IN ('camera_vin', 'manual_vin', 'kenny_url', 'plate', 'manual_match', 'unknown')),

    confidence REAL CHECK (confidence >= 0 AND confidence <= 1),
    scanned_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    notes TEXT,

    FOREIGN KEY (visit_branch_id) REFERENCES visit_branches(id) ON DELETE CASCADE,
    FOREIGN KEY (vehicle_id) REFERENCES vehicles(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS part_observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    vehicle_scan_id INTEGER NOT NULL,
    vehicle_part_id INTEGER,
    part_id INTEGER,

    custom_part_name TEXT,

    status TEXT NOT NULL
        CHECK (status IN ('present', 'missing', 'damaged', 'inaccessible', 'unknown', 'not_checked')),

    condition_notes TEXT,
    photo_path TEXT,

    observed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (vehicle_scan_id) REFERENCES vehicle_scans(id) ON DELETE CASCADE,
    FOREIGN KEY (vehicle_part_id) REFERENCES vehicle_parts(id) ON DELETE SET NULL,
    FOREIGN KEY (part_id) REFERENCES part_definitions(id) ON DELETE SET NULL,

    CHECK (
        vehicle_part_id IS NOT NULL
        OR part_id IS NOT NULL
        OR custom_part_name IS NOT NULL
    )
);

-- part_pull_attempts: replace visit_id with visit_branch_id
CREATE TABLE IF NOT EXISTS part_pull_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    vehicle_part_id INTEGER NOT NULL,
    visit_branch_id INTEGER NOT NULL,
    opportunity_id INTEGER,

    attempted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    success INTEGER NOT NULL CHECK (success IN (0, 1)),
    failed_reason TEXT,

    estimated_before_attempt_seconds INTEGER,
    actual_time_seconds INTEGER,

    personal_difficulty_rating INTEGER CHECK (personal_difficulty_rating BETWEEN 1 AND 10),

    requires_special_tools INTEGER DEFAULT 0 CHECK (requires_special_tools IN (0, 1)),
    tools_used TEXT,
    tool_problem TEXT,
    access_problem TEXT,

    condition TEXT,
    oem_part_number TEXT,
    serial_number TEXT,

    bolts_rusted INTEGER DEFAULT 0 CHECK (bolts_rusted IN (0, 1)),
    damaged_before_removal INTEGER DEFAULT 0 CHECK (damaged_before_removal IN (0, 1)),
    damaged_during_removal INTEGER DEFAULT 0 CHECK (damaged_during_removal IN (0, 1)),
    broken_during_removal INTEGER DEFAULT 0 CHECK (broken_during_removal IN (0, 1)),

    notes TEXT,

    FOREIGN KEY (vehicle_part_id) REFERENCES vehicle_parts(id) ON DELETE CASCADE,
    FOREIGN KEY (visit_branch_id) REFERENCES visit_branches(id) ON DELETE CASCADE,
    FOREIGN KEY (opportunity_id) REFERENCES opportunities(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS harvested_parts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    pull_attempt_id INTEGER UNIQUE,
    vehicle_part_id INTEGER NOT NULL,

    actual_position TEXT DEFAULT 'unknown',

    oem_part_number TEXT,
    serial_number TEXT,

    condition TEXT,
    storage_location TEXT,

    acquisition_cost REAL DEFAULT 0,
    allocated_visit_cost REAL DEFAULT 0,

    harvested_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    notes TEXT,

    FOREIGN KEY (pull_attempt_id) REFERENCES part_pull_attempts(id) ON DELETE SET NULL,
    FOREIGN KEY (vehicle_part_id) REFERENCES vehicle_parts(id) ON DELETE CASCADE
);

-- Fitment proof is your real-world compatibility evidence.
CREATE TABLE IF NOT EXISTS fitment_proofs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    harvested_part_id INTEGER,
    vehicle_part_id INTEGER,
    vehicle_id INTEGER,

    oem_part_number TEXT,
    serial_number TEXT,

    proof_type TEXT NOT NULL
        CHECK (proof_type IN ('observed_in_vehicle', 'sold_fitment', 'buyer_confirmed', 'part_number_match', 'manual_research', 'other')),

    confidence REAL CHECK (confidence >= 0 AND confidence <= 1),

    notes TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (harvested_part_id) REFERENCES harvested_parts(id) ON DELETE SET NULL,
    FOREIGN KEY (vehicle_part_id) REFERENCES vehicle_parts(id) ON DELETE SET NULL,
    FOREIGN KEY (vehicle_id) REFERENCES vehicles(id) ON DELETE SET NULL
);

-- ============================================================
-- LISTINGS / SALES
-- ============================================================


CREATE TABLE IF NOT EXISTS listings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    harvested_part_id INTEGER NOT NULL,

    platform TEXT NOT NULL
        CHECK (platform IN ('ebay', 'facebook_marketplace', 'kijiji', 'local', 'other')),

    listing_url TEXT,
    title TEXT,

    listed_price REAL,
    shipping_charged REAL DEFAULT 0,
    currency TEXT DEFAULT 'CAD',

    listing_status TEXT NOT NULL DEFAULT 'draft'
        CHECK (listing_status IN (
        'draft',
        'active',
        'sold',
        'returned',
        'relisted',
        'ended',
        'cancelled'
    )),

    listed_at TEXT,
    ended_at TEXT,

    notes TEXT,

    FOREIGN KEY (harvested_part_id) REFERENCES harvested_parts(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS listing_status_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    listing_id INTEGER NOT NULL,

    old_status TEXT,
    new_status TEXT NOT NULL
        CHECK (new_status IN (
            'draft',
            'active',
            'sold',
            'returned',
            'relisted',
            'ended',
            'cancelled'
        )),

    reason TEXT,
    notes TEXT,

    changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (listing_id) REFERENCES listings(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS sales (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    listing_id INTEGER,
    harvested_part_id INTEGER NOT NULL,

    sold_date TEXT NOT NULL,

    sold_price REAL NOT NULL,
    
    shipping_charged REAL DEFAULT 0,

    platform_fees REAL DEFAULT 0,
    shipping_cost REAL DEFAULT 0,
    other_costs REAL DEFAULT 0,

    net_profit REAL,

    days_to_sale INTEGER DEFAULT NULL,

    buyer_location TEXT,

    returned INTEGER NOT NULL DEFAULT 0 CHECK (returned IN (0, 1)),
    return_reason TEXT,

    returned_at TEXT,
    refund_amount REAL DEFAULT 0,
    return_shipping_cost REAL DEFAULT 0,


    currency TEXT DEFAULT 'CAD',

    notes TEXT,

    FOREIGN KEY (listing_id) REFERENCES listings(id) ON DELETE SET NULL,
    FOREIGN KEY (harvested_part_id) REFERENCES harvested_parts(id) ON DELETE CASCADE
);

-- Optional materialized knowledge table.
-- Early on, you can mostly rely on the view later in this file.
CREATE TABLE IF NOT EXISTS known_profitable_parts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    part_id INTEGER NOT NULL,
    part_vehicle_rule_id INTEGER,

    oem_part_number TEXT,

    avg_sale_price REAL,
    avg_net_profit REAL,
    avg_days_to_sale REAL,

    success_count INTEGER NOT NULL DEFAULT 0,
    failure_count INTEGER NOT NULL DEFAULT 0,

    confidence REAL CHECK (confidence >= 0 AND confidence <= 1),

    last_confirmed_at TEXT,

    notes TEXT,

    FOREIGN KEY (part_id) REFERENCES part_definitions(id) ON DELETE CASCADE,
    FOREIGN KEY (part_vehicle_rule_id) REFERENCES part_vehicle_rules(id) ON DELETE SET NULL,

    UNIQUE (part_id, part_vehicle_rule_id, oem_part_number)
);

-- ============================================================
-- INDEXES
-- ============================================================

-- External catalog intelligence (e.g. RockAuto). Prior/catalog data only,
-- NOT market/resale proof. Used to enrich SoldComps queries and inform operators.
CREATE TABLE IF NOT EXISTS catalog_part_intelligence (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    source TEXT NOT NULL DEFAULT 'rockauto',

    vehicle_id INTEGER,
    vehicle_fingerprint TEXT,
    year INTEGER,
    make TEXT,
    model TEXT,

    part_name TEXT,
    category TEXT,
    aftermarket_part_number TEXT,
    brand TEXT,

    new_price REAL,
    currency TEXT,
    part_grade TEXT,
    fitment_notes TEXT,
    image_url TEXT,
    source_url TEXT,

    confidence REAL CHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 1)),
    raw_json TEXT,

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (vehicle_id) REFERENCES vehicles(id) ON DELETE SET NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_catalog_part_intelligence_key
ON catalog_part_intelligence(
    source,
    COALESCE(vehicle_fingerprint, ''),
    LOWER(COALESCE(part_name, '')),
    COALESCE(aftermarket_part_number, '')
);

CREATE INDEX IF NOT EXISTS idx_catalog_part_intelligence_vehicle
ON catalog_part_intelligence(vehicle_id);

CREATE INDEX IF NOT EXISTS idx_vehicles_branch_id
ON vehicles(branch_id);

CREATE INDEX IF NOT EXISTS idx_vehicles_make_model_year
ON vehicles(make, model, year);

CREATE INDEX IF NOT EXISTS idx_vehicles_research_fingerprint
ON vehicles(research_fingerprint);

CREATE INDEX IF NOT EXISTS idx_vehicles_base_vehicle_signature
ON vehicles(base_vehicle_signature);

CREATE INDEX IF NOT EXISTS idx_vehicles_last_researched_at
ON vehicles(last_researched_at);

CREATE INDEX IF NOT EXISTS idx_vehicles_inventory_status
ON vehicles(inventory_status);

CREATE INDEX IF NOT EXISTS idx_vehicles_date_added
ON vehicles(date_added);

CREATE INDEX IF NOT EXISTS idx_vehicle_snapshots_vehicle_id
ON vehicle_snapshots(vehicle_id);

CREATE INDEX IF NOT EXISTS idx_vehicle_snapshots_scrape_run_branch_id
ON vehicle_snapshots(scrape_run_branch_id);

CREATE INDEX IF NOT EXISTS idx_vehicle_parts_vehicle_id
ON vehicle_parts(vehicle_id);

CREATE INDEX IF NOT EXISTS idx_vehicle_parts_part_id
ON vehicle_parts(part_id);

CREATE INDEX IF NOT EXISTS idx_vehicle_parts_profit
ON vehicle_parts(latest_estimated_net_profit);

CREATE INDEX IF NOT EXISTS idx_part_definitions_category_id
ON part_definitions(category_id);

CREATE INDEX IF NOT EXISTS idx_part_aliases_alias
ON part_aliases(alias);

CREATE INDEX IF NOT EXISTS idx_market_comps_part_id
ON market_comps(part_id);

CREATE INDEX IF NOT EXISTS idx_market_comps_vehicle_part_id
ON market_comps(vehicle_part_id);

CREATE INDEX IF NOT EXISTS idx_market_comps_query
ON market_comps(search_query);

CREATE INDEX IF NOT EXISTS idx_market_comps_platform
ON market_comps(platform);

CREATE INDEX IF NOT EXISTS idx_market_comps_scraped_at
ON market_comps(scraped_at);

CREATE UNIQUE INDEX IF NOT EXISTS idx_market_comps_unique_url
ON market_comps(url)
WHERE url IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS idx_part_definitions_unique_uncategorized_name
ON part_definitions(name_en)
WHERE category_id IS NULL;

CREATE INDEX IF NOT EXISTS idx_sales_listing_id
ON sales(listing_id);

CREATE INDEX IF NOT EXISTS idx_listing_status_history_listing_id
ON listing_status_history(listing_id);

CREATE INDEX IF NOT EXISTS idx_part_vehicle_rules_fitment
ON part_vehicle_rules(make, model, year_start, year_end);

CREATE INDEX IF NOT EXISTS idx_part_vehicle_rules_oem
ON part_vehicle_rules(oem_part_number);

CREATE INDEX IF NOT EXISTS idx_price_estimates_vehicle_part_id
ON price_estimates(vehicle_part_id);

CREATE INDEX IF NOT EXISTS idx_price_estimates_created_at
ON price_estimates(created_at);

CREATE INDEX IF NOT EXISTS idx_opportunities_vehicle_part_id
ON opportunities(vehicle_part_id);

CREATE INDEX IF NOT EXISTS idx_opportunities_status
ON opportunities(status);

CREATE INDEX IF NOT EXISTS idx_opportunities_profit
ON opportunities(estimated_net_profit);

CREATE INDEX IF NOT EXISTS idx_opportunities_urgency
ON opportunities(urgency_score);

CREATE INDEX IF NOT EXISTS idx_operator_trips_branch_id
ON operator_trips(branch_id);

CREATE INDEX IF NOT EXISTS idx_operator_trips_status
ON operator_trips(status);

CREATE INDEX IF NOT EXISTS idx_operator_trip_items_trip_id
ON operator_trip_items(trip_id);

CREATE INDEX IF NOT EXISTS idx_operator_trip_items_opportunity_id
ON operator_trip_items(opportunity_id);

CREATE INDEX IF NOT EXISTS idx_field_feedback_vehicle_id
ON field_feedback(vehicle_id);

CREATE INDEX IF NOT EXISTS idx_field_feedback_vehicle_part_id
ON field_feedback(vehicle_part_id);

CREATE INDEX IF NOT EXISTS idx_field_feedback_part_fingerprint
ON field_feedback(part_fingerprint);

CREATE INDEX IF NOT EXISTS idx_field_feedback_vehicle_fingerprint
ON field_feedback(vehicle_fingerprint);

CREATE INDEX IF NOT EXISTS idx_field_feedback_outcome
ON field_feedback(outcome);

CREATE INDEX IF NOT EXISTS idx_opportunity_failures_vehicle_part_id
ON opportunity_failures(vehicle_part_id);

CREATE INDEX IF NOT EXISTS idx_opportunity_failures_part_fingerprint
ON opportunity_failures(part_fingerprint);

CREATE INDEX IF NOT EXISTS idx_opportunity_failures_vehicle_fingerprint
ON opportunity_failures(vehicle_fingerprint);

CREATE INDEX IF NOT EXISTS idx_opportunity_failures_failure_type
ON opportunity_failures(failure_type);

CREATE INDEX IF NOT EXISTS idx_visit_branches_branch_id
ON visit_branches(branch_id);

CREATE INDEX IF NOT EXISTS idx_vehicle_scans_visit_branch_id
ON vehicle_scans(visit_branch_id);

CREATE INDEX IF NOT EXISTS idx_part_pull_attempts_visit_branch_id
ON part_pull_attempts(visit_branch_id);

CREATE INDEX IF NOT EXISTS idx_vehicle_scans_vehicle_id
ON vehicle_scans(vehicle_id);

CREATE INDEX IF NOT EXISTS idx_part_observations_vehicle_part_id
ON part_observations(vehicle_part_id);

CREATE INDEX IF NOT EXISTS idx_part_observations_status
ON part_observations(status);

CREATE INDEX IF NOT EXISTS idx_part_pull_attempts_vehicle_part_id
ON part_pull_attempts(vehicle_part_id);

CREATE INDEX IF NOT EXISTS idx_part_pull_attempts_success
ON part_pull_attempts(success);

CREATE INDEX IF NOT EXISTS idx_harvested_parts_vehicle_part_id
ON harvested_parts(vehicle_part_id);

CREATE INDEX IF NOT EXISTS idx_listings_harvested_part_id
ON listings(harvested_part_id);

CREATE INDEX IF NOT EXISTS idx_listings_status
ON listings(listing_status);

CREATE INDEX IF NOT EXISTS idx_sales_harvested_part_id
ON sales(harvested_part_id);

CREATE INDEX IF NOT EXISTS idx_sales_sold_date
ON sales(sold_date);

CREATE INDEX IF NOT EXISTS idx_sales_net_profit
ON sales(net_profit);

CREATE INDEX IF NOT EXISTS idx_fitment_proofs_part_number
ON fitment_proofs(oem_part_number);

CREATE INDEX IF NOT EXISTS idx_known_profitable_parts_part_id
ON known_profitable_parts(part_id);

-- ============================================================
-- TRIGGERS
-- ============================================================

-- When a sale is recorded, mark the related opportunity sold if not already further.
CREATE TRIGGER IF NOT EXISTS trg_sales_mark_opportunity_sold
AFTER INSERT ON sales
BEGIN
    UPDATE opportunities
    SET status = 'sold'
    WHERE id = (
        SELECT ppa.opportunity_id
        FROM harvested_parts hp
        JOIN part_pull_attempts ppa ON ppa.id = hp.pull_attempt_id
        WHERE hp.id = NEW.harvested_part_id
    )
    AND status IN ('candidate', 'attempted', 'pulled');
END;

-- When a sale is recorded, calculate net profit.
CREATE TRIGGER IF NOT EXISTS trg_sales_calculate_net_profit_insert
AFTER INSERT ON sales
BEGIN
    UPDATE sales
    SET net_profit =
        COALESCE(NEW.sold_price, 0)
        + COALESCE(NEW.shipping_charged, 0)
        - COALESCE(NEW.platform_fees, 0)
        - COALESCE(NEW.shipping_cost, 0)
        - COALESCE(NEW.other_costs, 0)
        - COALESCE(NEW.refund_amount, 0)
        - COALESCE(NEW.return_shipping_cost, 0)
        - COALESCE((
            SELECT hp.acquisition_cost
            FROM harvested_parts hp
            WHERE hp.id = NEW.harvested_part_id
        ), 0)
        - COALESCE((
            SELECT hp.allocated_visit_cost
            FROM harvested_parts hp
            WHERE hp.id = NEW.harvested_part_id
        ), 0)
    WHERE id = NEW.id;
END;

-- When a sale is updated, recalculate net profit if relevant fields changed.
CREATE TRIGGER IF NOT EXISTS trg_sales_calculate_net_profit_update
AFTER UPDATE OF
    sold_price,
    shipping_charged,
    platform_fees,
    shipping_cost,
    other_costs,
    refund_amount,
    return_shipping_cost,
    harvested_part_id
ON sales
BEGIN
    UPDATE sales
    SET net_profit =
        COALESCE(NEW.sold_price, 0)
        + COALESCE(NEW.shipping_charged, 0)
        - COALESCE(NEW.platform_fees, 0)
        - COALESCE(NEW.shipping_cost, 0)
        - COALESCE(NEW.other_costs, 0)
        - COALESCE(NEW.refund_amount, 0)
        - COALESCE(NEW.return_shipping_cost, 0)
        - COALESCE((
            SELECT hp.acquisition_cost
            FROM harvested_parts hp
            WHERE hp.id = NEW.harvested_part_id
        ), 0)
        - COALESCE((
            SELECT hp.allocated_visit_cost
            FROM harvested_parts hp
            WHERE hp.id = NEW.harvested_part_id
        ), 0)
    WHERE id = NEW.id;
END;

-- Keep listing status history.
CREATE TRIGGER IF NOT EXISTS trg_listing_status_history
AFTER UPDATE OF listing_status ON listings
WHEN OLD.listing_status != NEW.listing_status
BEGIN
    INSERT INTO listing_status_history (
        listing_id,
        old_status,
        new_status,
        changed_at
    )
    VALUES (
        NEW.id,
        OLD.listing_status,
        NEW.listing_status,
        CURRENT_TIMESTAMP
    );
END;



-- Keep vehicle_parts latest estimate fields synced when a new estimate is inserted.
CREATE TRIGGER IF NOT EXISTS trg_price_estimates_update_vehicle_parts
AFTER INSERT ON price_estimates
BEGIN
    UPDATE vehicle_parts
    SET
        latest_estimated_resale_price = NEW.estimated_resale_price,
        latest_estimated_shipping_cost = NEW.estimated_shipping_cost,
        latest_estimated_platform_fees = NEW.estimated_platform_fees,
        latest_estimated_net_profit = NEW.estimated_net_profit,
        profit_confidence = NEW.confidence,
        pricing_reason = NEW.pricing_reason,
        updated_at = CURRENT_TIMESTAMP
    WHERE id = NEW.vehicle_part_id;
END;

-- When a sale is recorded from a listing, mark listing sold.
CREATE TRIGGER IF NOT EXISTS trg_sales_mark_listing_sold
AFTER INSERT ON sales
WHEN NEW.listing_id IS NOT NULL
BEGIN
    UPDATE listings
    SET
        listing_status = 'sold',
        ended_at = COALESCE(ended_at, NEW.sold_date)
    WHERE id = NEW.listing_id;
END;

-- When opportunity becomes pulled/sold/failed, stamp resolved_at if empty.
CREATE TRIGGER IF NOT EXISTS trg_opportunities_resolved_timestamp
AFTER UPDATE OF status ON opportunities
WHEN NEW.status IN ('pulled', 'sold', 'failed', 'skipped', 'expired') AND NEW.resolved_at IS NULL
BEGIN
    UPDATE opportunities
    SET resolved_at = CURRENT_TIMESTAMP
    WHERE id = NEW.id;
END;

-- When a pull attempt succeeds, update opportunity status to attempted if not already further.
CREATE TRIGGER IF NOT EXISTS trg_pull_attempt_update_opportunity_attempted
AFTER INSERT ON part_pull_attempts
WHEN NEW.opportunity_id IS NOT NULL
BEGIN
    UPDATE opportunities
    SET status = CASE
        WHEN NEW.success = 1 THEN 'pulled'
        ELSE 'failed'
    END
    WHERE id = NEW.opportunity_id
      AND status IN ('candidate', 'attempted');
END;

-- ============================================================
-- VIEWS
-- ============================================================

-- Flattened view of known profitable parts with fitment signature for easier matching.
CREATE VIEW IF NOT EXISTS v_known_profitable_parts AS
SELECT
    kpp.id,
    kpp.part_id,
    pd.name_en AS part_name,

    kpp.oem_part_number,

    pvr.make || '|' ||
    pvr.model || '|' ||
    COALESCE(pvr.year_start, '') || '-' || COALESCE(pvr.year_end, '') || '|' ||
    COALESCE(pvr.trim_pattern, '') || '|' ||
    COALESCE(pvr.engine_pattern, '') || '|' ||
    COALESCE(pvr.transmission_pattern, '') AS fitment_signature,

    kpp.avg_sale_price,
    kpp.avg_net_profit,
    kpp.avg_days_to_sale,
    kpp.success_count,
    kpp.failure_count,
    kpp.confidence,
    kpp.last_confirmed_at

FROM known_profitable_parts kpp
JOIN part_definitions pd ON pd.id = kpp.part_id
LEFT JOIN part_vehicle_rules pvr ON pvr.id = kpp.part_vehicle_rule_id;


-- Current opportunity board.
CREATE VIEW IF NOT EXISTS v_current_opportunities AS
SELECT
    o.id AS opportunity_id,
    o.status,
    o.source,
    o.estimated_net_profit,
    o.confidence,
    o.urgency_score,
    o.reasoning,
    o.created_at,

    vp.id AS vehicle_part_id,
    vp.kenny_price,
    vp.core_price,
    vp.actual_position,

    pd.id AS part_id,
    pd.name_en AS part_name,
    pc.name AS category_name,

    v.id AS vehicle_id,
    v.vin,
    v.year,
    v.make,
    v.model,
    v.trim,
    v.vehicle_url,
    v.date_added,
    v.inventory_status,

    b.name AS branch_name,
    b.city AS branch_city

FROM opportunities o
JOIN vehicle_parts vp ON vp.id = o.vehicle_part_id
JOIN part_definitions pd ON pd.id = vp.part_id
LEFT JOIN part_categories pc ON pc.id = pd.category_id
JOIN vehicles v ON v.id = vp.vehicle_id
LEFT JOIN branches b ON b.id = v.branch_id
WHERE o.status IN ('candidate', 'attempted');

-- Vehicle profit history from actual sales.
CREATE VIEW IF NOT EXISTS v_vehicle_profit_history AS
SELECT
    v.id AS vehicle_id,
    v.year,
    v.make,
    v.model,
    v.trim,
    v.vin,

    b.name AS branch_name,

    COUNT(s.id) AS sales_count,
    SUM(s.net_profit) AS total_net_profit,
    AVG(s.net_profit) AS avg_net_profit,
    AVG(s.days_to_sale) AS avg_days_to_sale,

    MIN(s.sold_date) AS first_sale_date,
    MAX(s.sold_date) AS last_sale_date

FROM sales s
JOIN harvested_parts hp ON hp.id = s.harvested_part_id
JOIN vehicle_parts vp ON vp.id = hp.vehicle_part_id
JOIN vehicles v ON v.id = vp.vehicle_id
LEFT JOIN branches b ON b.id = v.branch_id
WHERE s.returned = 0
GROUP BY v.id;

-- Confirmed profitable parts, derived directly from real sales.
CREATE VIEW IF NOT EXISTS v_confirmed_profitable_parts AS
SELECT
    pd.id AS part_id,
    pd.name_en AS part_name,
    pc.name AS category_name,

    v.make,
    v.model,
    MIN(v.year) AS year_min,
    MAX(v.year) AS year_max,

    COUNT(s.id) AS success_count,
    AVG(s.sold_price) AS avg_sale_price,
    AVG(s.net_profit) AS avg_net_profit,
    AVG(s.days_to_sale) AS avg_days_to_sale,
    MAX(s.sold_date) AS last_confirmed_at

FROM sales s
JOIN harvested_parts hp ON hp.id = s.harvested_part_id
JOIN vehicle_parts vp ON vp.id = hp.vehicle_part_id
JOIN part_definitions pd ON pd.id = vp.part_id
LEFT JOIN part_categories pc ON pc.id = pd.category_id
JOIN vehicles v ON v.id = vp.vehicle_id
WHERE s.returned = 0
GROUP BY
    pd.id,
    v.make,
    v.model;

-- Branch depletion / observation summary.
CREATE VIEW IF NOT EXISTS v_branch_part_survival_summary AS
SELECT
    b.id AS branch_id,
    b.name AS branch_name,

    pd.id AS part_id,
    pd.name_en AS part_name,

    po.status,

    COUNT(po.id) AS observation_count

FROM part_observations po
JOIN vehicle_scans vs ON vs.id = po.vehicle_scan_id
JOIN visit_branches vb ON vb.id = vs.visit_branch_id
JOIN branches b ON b.id = vb.branch_id
LEFT JOIN part_definitions pd ON pd.id = COALESCE(
    po.part_id,
    (
        SELECT vp.part_id
        FROM vehicle_parts vp
        WHERE vp.id = po.vehicle_part_id
    )
)
GROUP BY
    b.id,
    pd.id,
    po.status;

CREATE VIEW IF NOT EXISTS part_experience_summary AS
SELECT
    part_fingerprint,
    part_name,
    COUNT(id) AS times_checked,
    SUM(CASE WHEN outcome = 'found' THEN 1 ELSE 0 END) AS times_found,
    SUM(CASE WHEN outcome = 'missing' THEN 1 ELSE 0 END) AS times_missing,
    SUM(CASE WHEN outcome = 'pulled' THEN 1 ELSE 0 END) AS times_pulled,
    SUM(CASE WHEN outcome = 'damaged' THEN 1 ELSE 0 END) AS times_damaged,
    AVG(pull_difficulty) AS avg_pull_difficulty,
    AVG(time_to_pull_minutes) AS avg_time_to_pull_minutes,
    MAX(checked_at) AS last_checked_at
FROM field_feedback
GROUP BY
    part_fingerprint,
    part_name;

CREATE VIEW IF NOT EXISTS part_depletion_signals AS
SELECT
    part_fingerprint,
    part_name,
    vehicle_id,
    MIN(checked_at) AS first_checked_at,
    MAX(checked_at) AS last_checked_at,
    SUM(CASE WHEN outcome IN ('missing', 'sold_already') THEN 1 ELSE 0 END) AS missing_count,
    SUM(CASE WHEN outcome IN ('found', 'pulled') THEN 1 ELSE 0 END) AS found_count,
    CASE
        WHEN SUM(CASE WHEN outcome IN ('missing', 'sold_already') THEN 1 ELSE 0 END)
             > SUM(CASE WHEN outcome IN ('found', 'pulled') THEN 1 ELSE 0 END)
        THEN 'high'
        WHEN SUM(CASE WHEN outcome IN ('missing', 'sold_already') THEN 1 ELSE 0 END) > 0
        THEN 'medium'
        ELSE 'low'
    END AS depletion_signal
FROM field_feedback
GROUP BY
    part_fingerprint,
    part_name,
    vehicle_id;

CREATE VIEW IF NOT EXISTS part_depletion_summary AS
SELECT
    part_fingerprint,
    part_name,
    COUNT(DISTINCT vehicle_id) AS vehicles_checked,
    SUM(CASE WHEN outcome IN ('found', 'pulled') THEN 1 ELSE 0 END) AS total_found_count,
    SUM(CASE WHEN outcome IN ('missing', 'sold_already') THEN 1 ELSE 0 END) AS total_missing_count,
    SUM(CASE WHEN outcome = 'damaged' THEN 1 ELSE 0 END) AS total_damaged_count,
    SUM(CASE WHEN outcome = 'pulled' THEN 1 ELSE 0 END) AS total_pulled_count,
    MIN(checked_at) AS first_checked_at,
    MAX(checked_at) AS last_checked_at,
    CASE
        WHEN SUM(CASE WHEN outcome IN ('missing', 'sold_already') THEN 1 ELSE 0 END)
             > SUM(CASE WHEN outcome IN ('found', 'pulled') THEN 1 ELSE 0 END)
        THEN 'high'
        WHEN SUM(CASE WHEN outcome IN ('missing', 'sold_already') THEN 1 ELSE 0 END) > 0
        THEN 'medium'
        WHEN SUM(CASE WHEN outcome IN ('found', 'pulled') THEN 1 ELSE 0 END) > 0
        THEN 'low'
        ELSE 'unknown'
    END AS depletion_signal
FROM field_feedback
GROUP BY
    part_fingerprint,
    part_name;

CREATE VIEW IF NOT EXISTS failure_memory_summary AS
SELECT
    part_fingerprint,
    COUNT(id) AS failure_count,
    MAX(severity) AS max_severity,
    GROUP_CONCAT(DISTINCT failure_type) AS common_failure_types,
    MAX(created_at) AS latest_failure_at
FROM opportunity_failures
GROUP BY part_fingerprint;

-- Simple vehicle opportunity ranking using latest estimates.
CREATE VIEW IF NOT EXISTS v_vehicle_rankings_simple AS
SELECT
    v.id AS vehicle_id,
    v.vin,
    v.year,
    v.make,
    v.model,
    v.trim,
    v.vehicle_url,

    b.name AS branch_name,

    COUNT(vp.id) AS priced_part_count,

    SUM(
        CASE
            WHEN vp.latest_estimated_net_profit IS NOT NULL
            THEN vp.latest_estimated_net_profit
            ELSE 0
        END
    ) AS total_estimated_net_profit,

    MAX(vp.latest_estimated_net_profit) AS best_single_part_profit,

    AVG(vp.profit_confidence) AS avg_profit_confidence,

    v.date_added,
    v.inventory_status

FROM vehicles v
LEFT JOIN branches b ON b.id = v.branch_id
LEFT JOIN vehicle_parts vp ON vp.vehicle_id = v.id
WHERE v.inventory_status = 'available'
GROUP BY v.id
ORDER BY total_estimated_net_profit DESC;

COMMIT;
