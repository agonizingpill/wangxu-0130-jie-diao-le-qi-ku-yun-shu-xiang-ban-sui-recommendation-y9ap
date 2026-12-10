-- 开场节目装箱与报幕（wangxu-0130 开场变体）
-- 一个开场必须运齐一个节目的全部声部；声部候选来自库内已核准荐单链。
-- 场号（show_no）是报幕回执的领域幂等键；晚到的巡演撤销记录把场置为 stopped。

CREATE TABLE IF NOT EXISTS opening_programs (
    program_ref TEXT PRIMARY KEY CHECK(length(program_ref) BETWEEN 1 AND 80),  -- 节目号（如 program-oboe-solo）
    title TEXT NOT NULL CHECK(length(title) BETWEEN 1 AND 200),                 -- 节目名（双簧管独奏 / 长笛二重奏）
    sequence INTEGER NOT NULL DEFAULT 1 CHECK(sequence BETWEEN 0 AND 10000),   -- 海报/开场顺序，小者先定为开场
    poster INTEGER NOT NULL DEFAULT 0 CHECK(poster IN (0,1)),                 -- 是否已登海报（独奏已登）
    tour_ref TEXT CHECK(tour_ref IS NULL OR length(tour_ref) BETWEEN 1 AND 80),
    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','retired')),
    source TEXT NOT NULL DEFAULT 'operator' CHECK(length(source) BETWEEN 1 AND 80),
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS opening_programs_order ON opening_programs(sequence, program_ref);

CREATE TABLE IF NOT EXISTS opening_parts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    program_ref TEXT NOT NULL REFERENCES opening_programs(program_ref),
    part_ref TEXT NOT NULL CHECK(length(part_ref) BETWEEN 1 AND 80),           -- 声部号（part-oboe / part-flute）
    label TEXT NOT NULL DEFAULT '',                                           -- 声部中文名（双簧管 / 长笛）
    family TEXT NOT NULL DEFAULT '',                                          -- 乐器族（oboe / flute，兼容中文）
    need INTEGER NOT NULL DEFAULT 1 CHECK(need BETWEEN 1 AND 20),             -- 该声部需要的乐器数（二重奏长笛=2）
    position INTEGER NOT NULL DEFAULT 1 CHECK(position >= 1),
    UNIQUE(program_ref, part_ref)
);
CREATE INDEX IF NOT EXISTS opening_parts_program ON opening_parts(program_ref, position);

-- 团务为每个声部填写的“能用的乐器号”；配器时仍须与库里核准荐单链核对。
CREATE TABLE IF NOT EXISTS opening_part_options (
    program_ref TEXT NOT NULL,
    part_ref TEXT NOT NULL,
    instrument_ref TEXT NOT NULL CHECK(length(instrument_ref) BETWEEN 1 AND 80),
    position INTEGER NOT NULL DEFAULT 1 CHECK(position >= 1),
    PRIMARY KEY (program_ref, part_ref, instrument_ref)
);
CREATE INDEX IF NOT EXISTS opening_part_options_instrument
    ON opening_part_options(instrument_ref);

-- 场号报幕回执：首次报幕的节目与各声部乐器号以 JSON 快照永久留存，
-- 之后的停演只改 status / 撤销字段，不改写当时报的内容。
CREATE TABLE IF NOT EXISTS opening_shows (
    show_no TEXT PRIMARY KEY CHECK(length(show_no) BETWEEN 1 AND 80),        -- 场号（同场重试的幂等键）
    tour_ref TEXT CHECK(tour_ref IS NULL OR length(tour_ref) BETWEEN 1 AND 80),
    program_ref TEXT NOT NULL CHECK(length(program_ref) BETWEEN 1 AND 80),
    program_title TEXT NOT NULL CHECK(length(program_title) BETWEEN 1 AND 200),
    capacity_kg INTEGER NOT NULL CHECK(capacity_kg BETWEEN 1 AND 2000),       -- 车上剩余载重（题目 12kg）
    total_mass_kg INTEGER NOT NULL CHECK(total_mass_kg >= 0),
    parts_json TEXT NOT NULL CHECK(length(parts_json) BETWEEN 2 AND 20000),   -- 各声部配器快照
    part_instruments_json TEXT NOT NULL CHECK(length(part_instruments_json) BETWEEN 2 AND 20000),
    instrument_numbers_json TEXT NOT NULL CHECK(length(instrument_numbers_json) BETWEEN 2 AND 20000),
    status TEXT NOT NULL DEFAULT 'announced' CHECK(status IN ('announced','stopped')),
    cancellation_ref TEXT,                                                    -- 晚到巡演撤销记录号
    cancellation_reason TEXT,
    cancelled_at TEXT,
    request_digest TEXT NOT NULL CHECK(length(request_digest) = 64),
    source TEXT NOT NULL DEFAULT 'operator' CHECK(length(source) BETWEEN 1 AND 80),
    result_json TEXT NOT NULL,                                                -- 首次报幕完整回执（重试原样返回）
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS opening_shows_tour ON opening_shows(tour_ref) WHERE tour_ref IS NOT NULL;
CREATE INDEX IF NOT EXISTS opening_shows_status ON opening_shows(status);

-- 晚到的巡演撤销记录（凭证号去重；一条记录可按场号或巡演号作用于一场/多场）。
CREATE TABLE IF NOT EXISTS opening_cancellations (
    cancellation_ref TEXT PRIMARY KEY CHECK(length(cancellation_ref) BETWEEN 1 AND 80),
    show_no TEXT,
    tour_ref TEXT,
    reason TEXT NOT NULL DEFAULT '',
    arrived_at TEXT,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS opening_cancellations_show ON opening_cancellations(show_no) WHERE show_no IS NOT NULL;
CREATE INDEX IF NOT EXISTS opening_cancellations_tour ON opening_cancellations(tour_ref) WHERE tour_ref IS NOT NULL;
