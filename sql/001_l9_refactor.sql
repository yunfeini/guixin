-- Guixin L9 refactor baseline.
-- Supabase PostgreSQL 15+ / pgvector. No Elasticsearch.
-- Purpose:
--   1. Replace result-only skill snapshots with an auditable ability ledger.
--   2. Publish 32/128/1024 candidate vectors for layered recall.
--   3. Persist B-side requirement profiles and search replay artifacts.
--   4. Keep old tables readable during dual-write migration.

create extension if not exists vector;
create extension if not exists pgcrypto;

-- ---------------------------------------------------------------------------
-- 1. Locked ability foundation
-- ---------------------------------------------------------------------------

create table if not exists public.ability_library (
    atom_id smallint primary key check (atom_id between 1 and 1024),
    skill_name varchar(64) unique not null,
    domain varchar(32) not null,
    description text,
    is_locked boolean not null default true,
    created_at timestamptz not null default now(),
    constraint chk_ability_library_locked check (is_locked = true)
);

create table if not exists public.ability_taxonomy_nodes (
    id uuid primary key default gen_random_uuid(),
    ability_code text unique not null,
    ability_name text not null,
    layer smallint not null check (layer in (32, 128, 1024)),
    atom_id smallint null references public.ability_library(atom_id),
    parent_id uuid null references public.ability_taxonomy_nodes(id),
    vector_index integer not null check (vector_index >= 1 and vector_index <= 1024),
    status text not null default 'active' check (status in ('active', 'deprecated')),
    metadata jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default now(),
    constraint chk_taxonomy_atom_layer check (
        (layer = 1024 and atom_id is not null)
        or (layer in (32, 128) and atom_id is null)
    )
);

create unique index if not exists idx_taxonomy_layer_vector_index
    on public.ability_taxonomy_nodes (layer, vector_index)
    where status = 'active';

create table if not exists public.ability_taxonomy_edges (
    parent_id uuid not null references public.ability_taxonomy_nodes(id) on delete cascade,
    child_id uuid not null references public.ability_taxonomy_nodes(id) on delete cascade,
    weight numeric(6,5) not null check (weight >= 0 and weight <= 1),
    rollup_mode text not null default 'weighted_mean'
        check (rollup_mode in ('weighted_mean', 'max_pool', 'ema')),
    created_at timestamptz not null default now(),
    primary key (parent_id, child_id),
    constraint chk_taxonomy_no_self_edge check (parent_id <> child_id)
);

create table if not exists public.role_schemas (
    id uuid primary key default gen_random_uuid(),
    role_code text not null,
    version text not null,
    role_name text not null,
    dimensions jsonb not null,
    ability_weights jsonb not null,
    role_blueprint jsonb not null,
    version_status text not null default 'locked'
        check (version_status in ('draft', 'locked', 'archived')),
    created_at timestamptz not null default now(),
    unique (role_code, version),
    constraint chk_role_dimensions_count check (jsonb_array_length(dimensions) = 6),
    constraint chk_role_blueprint_object check (jsonb_typeof(role_blueprint) = 'object')
);

-- ---------------------------------------------------------------------------
-- 2. Dynamic question instances and ability ledger
-- ---------------------------------------------------------------------------

create table if not exists public.assessment_question_instances (
    id uuid primary key default gen_random_uuid(),
    assessment_id uuid not null references public.assessments(id) on delete cascade,
    source_question_bank_id uuid null references public.question_bank(id),
    question_type text not null check (question_type in ('sandbox_code', 'interview_prd')),
    round_no integer not null default 1,
    difficulty_level numeric(4,2) not null default 0.80 check (difficulty_level >= 0 and difficulty_level <= 1),
    generation_prompt_version text not null,
    question_payload jsonb not null,
    status text not null default 'active' check (status in ('active', 'voided', 'scored')),
    created_at timestamptz not null default now(),
    constraint chk_question_payload_object check (jsonb_typeof(question_payload) = 'object')
);

create index if not exists idx_assessment_question_instances_assessment
    on public.assessment_question_instances (assessment_id, round_no);

create table if not exists public.question_ability_bindings (
    question_instance_id uuid not null references public.assessment_question_instances(id) on delete cascade,
    atom_id smallint not null references public.ability_library(atom_id),
    layer smallint not null default 1024 check (layer in (32, 128, 1024)),
    weight numeric(6,5) not null check (weight >= 0 and weight <= 1),
    binding_source text not null check (binding_source in ('llm_generated', 'rule_mapped', 'human_reviewed')),
    confidence numeric(6,5) not null check (confidence >= 0 and confidence <= 1),
    created_at timestamptz not null default now(),
    primary key (question_instance_id, atom_id)
);

create index if not exists idx_question_ability_bindings_atom
    on public.question_ability_bindings (atom_id, question_instance_id);

create table if not exists public.question_ability_scores (
    id uuid primary key default gen_random_uuid(),
    question_instance_id uuid not null references public.assessment_question_instances(id) on delete cascade,
    assessment_id uuid not null references public.assessments(id) on delete cascade,
    candidate_id uuid not null references public.candidates(id) on delete cascade,
    atom_id smallint not null references public.ability_library(atom_id),
    raw_score numeric(5,2) not null check (raw_score >= 0 and raw_score <= 100),
    normalized_score numeric(6,5) not null check (normalized_score >= 0 and normalized_score <= 1),
    weight numeric(6,5) not null check (weight >= 0 and weight <= 1),
    contribution_score numeric(8,5) generated always as (normalized_score * weight) stored,
    score_source text not null check (score_source in ('ai_grader', 'objective_rule', 'human_override')),
    grader_version text not null,
    evidence jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default now(),
    constraint chk_score_evidence_object check (jsonb_typeof(evidence) = 'object')
);

create index if not exists idx_question_ability_scores_assessment
    on public.question_ability_scores (assessment_id, atom_id);

create index if not exists idx_question_ability_scores_candidate
    on public.question_ability_scores (candidate_id, atom_id, created_at desc);

create table if not exists public.assessment_ability_aggregates (
    assessment_id uuid not null references public.assessments(id) on delete cascade,
    candidate_id uuid not null references public.candidates(id) on delete cascade,
    atom_id smallint not null references public.ability_library(atom_id),
    layer smallint not null check (layer in (32, 128, 1024)),
    aggregation_mode text not null default 'weighted_mean',
    score numeric(6,5) not null check (score >= 0 and score <= 1),
    support_count integer not null default 0,
    support_weight numeric(8,5) not null default 0,
    source_question_count integer not null default 0,
    recomputed_at timestamptz not null default now(),
    primary key (assessment_id, atom_id)
);

create index if not exists idx_assessment_aggregates_candidate
    on public.assessment_ability_aggregates (candidate_id, atom_id);

create table if not exists public.candidate_ability_contributions (
    candidate_id uuid not null references public.candidates(id) on delete cascade,
    assessment_id uuid not null references public.assessments(id) on delete cascade,
    atom_id smallint not null references public.ability_library(atom_id),
    layer smallint not null check (layer in (32, 128, 1024)),
    score numeric(6,5) not null check (score >= 0 and score <= 1),
    weight numeric(8,5) not null default 1,
    version integer not null default 1,
    is_active boolean not null default true,
    created_at timestamptz not null default now(),
    primary key (candidate_id, assessment_id, atom_id, version)
);

create index if not exists idx_candidate_contributions_active
    on public.candidate_ability_contributions (candidate_id, atom_id, assessment_id)
    where is_active = true;

create table if not exists public.candidate_ability_snapshots (
    candidate_id uuid not null references public.candidates(id) on delete cascade,
    atom_id smallint not null references public.ability_library(atom_id),
    layer smallint not null check (layer in (32, 128, 1024)),
    score numeric(6,5) not null check (score >= 0 and score <= 1),
    aggregation_mode text not null default 'mean_of_assessments',
    assessment_count integer not null default 0,
    last_assessment_id uuid null references public.assessments(id),
    updated_at timestamptz not null default now(),
    primary key (candidate_id, atom_id)
);

create index if not exists idx_candidate_snapshots_atom
    on public.candidate_ability_snapshots (atom_id, score desc);

-- ---------------------------------------------------------------------------
-- 3. Published candidate vector assets
-- ---------------------------------------------------------------------------

create table if not exists public.candidate_vectors (
    candidate_id uuid primary key references public.candidates(id) on delete cascade,
    ability_vec_32 vector(32),
    ability_vec_128 vector(128),
    ability_vec_1024 vector(1024),
    profile_data jsonb not null default '{"verified_skills": [], "reranker_payload": ""}'::jsonb,
    vec_version text not null,
    last_certified_at timestamptz,
    updated_at timestamptz not null default now(),
    constraint chk_candidate_profile_verified_skills
        check (jsonb_typeof(profile_data->'verified_skills') = 'array'),
    constraint chk_candidate_profile_payload
        check (jsonb_typeof(profile_data->'reranker_payload') = 'string')
);

create index if not exists idx_candidate_vectors_profile_gin
    on public.candidate_vectors using gin (profile_data jsonb_path_ops);

create index if not exists idx_candidate_vectors_verified_skills_gin
    on public.candidate_vectors using gin ((profile_data->'verified_skills'));

create index if not exists idx_candidate_vectors_payload_fts
    on public.candidate_vectors using gin (
        to_tsvector('simple', coalesce(profile_data->>'reranker_payload', ''))
    );

create index if not exists idx_candidate_vectors_vec32_hnsw
    on public.candidate_vectors using hnsw (ability_vec_32 vector_cosine_ops)
    with (m = 16, ef_construction = 64);

create index if not exists idx_candidate_vectors_vec128_hnsw
    on public.candidate_vectors using hnsw (ability_vec_128 vector_cosine_ops)
    with (m = 16, ef_construction = 64);

create index if not exists idx_candidate_vectors_vec1024_hnsw
    on public.candidate_vectors using hnsw (ability_vec_1024 vector_cosine_ops)
    with (m = 16, ef_construction = 64);

-- ---------------------------------------------------------------------------
-- 4. B-side requirement profiles and replayable search sessions
-- ---------------------------------------------------------------------------

create table if not exists public.job_requirement_profiles (
    id uuid primary key default gen_random_uuid(),
    job_id uuid null references public.employer_jobs(id) on delete set null,
    query_text text not null,
    query_text_clean text not null,
    target_vec_32 vector(32),
    target_vec_128 vector(128),
    target_vec_1024 vector(1024),
    ability_weights jsonb not null default '{}'::jsonb,
    must_have_abilities jsonb not null default '[]'::jsonb,
    nice_to_have_abilities jsonb not null default '[]'::jsonb,
    llm_parse_payload jsonb not null default '{}'::jsonb,
    created_by uuid null references public.users(id),
    created_at timestamptz not null default now(),
    constraint chk_requirement_must_have_array check (jsonb_typeof(must_have_abilities) = 'array'),
    constraint chk_requirement_nice_have_array check (jsonb_typeof(nice_to_have_abilities) = 'array')
);

create index if not exists idx_requirement_profiles_created
    on public.job_requirement_profiles (created_at desc);

create index if not exists idx_requirement_profiles_vec32_hnsw
    on public.job_requirement_profiles using hnsw (target_vec_32 vector_cosine_ops)
    with (m = 16, ef_construction = 64);

create table if not exists public.search_sessions (
    id uuid primary key default gen_random_uuid(),
    requirement_profile_id uuid not null references public.job_requirement_profiles(id) on delete cascade,
    filters jsonb not null default '{}'::jsonb,
    mode text not null default 'layered_hybrid',
    recall_plan jsonb not null,
    rerank_model text not null default 'bge-reranker-mock',
    created_by uuid null references public.users(id),
    created_at timestamptz not null default now()
);

create index if not exists idx_search_sessions_profile
    on public.search_sessions (requirement_profile_id, created_at desc);

create table if not exists public.search_candidate_scores (
    search_session_id uuid not null references public.search_sessions(id) on delete cascade,
    candidate_id uuid not null references public.candidates(id) on delete cascade,
    score_32 numeric(6,5),
    score_128 numeric(6,5),
    score_1024 numeric(6,5),
    score_filter numeric(6,5),
    score_rerank numeric(6,5),
    final_score numeric(6,5),
    explanations jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default now(),
    primary key (search_session_id, candidate_id)
);

create index if not exists idx_search_scores_final
    on public.search_candidate_scores (search_session_id, final_score desc);

-- ---------------------------------------------------------------------------
-- 5. Supabase RPC signatures for layered recall
-- ---------------------------------------------------------------------------

create or replace function public.search_candidates_by_vec32(
    p_target vector(32),
    p_limit integer,
    p_filters jsonb default '{}'::jsonb
)
returns table(candidate_id uuid, rank integer, distance double precision)
language sql
stable
as $$
    select
        cv.candidate_id,
        row_number() over (order by cv.ability_vec_32 <=> p_target)::integer as rank,
        (cv.ability_vec_32 <=> p_target)::double precision as distance
    from public.candidate_vectors cv
    join public.candidates c on c.id = cv.candidate_id
    where c.is_visible = true
      and (p_filters ? 'city' is false or c.preferred_city = p_filters->>'city')
    order by cv.ability_vec_32 <=> p_target
    limit p_limit;
$$;

create or replace function public.search_candidates_by_vec128(
    p_target vector(128),
    p_candidate_ids uuid[],
    p_limit integer
)
returns table(candidate_id uuid, rank integer, distance double precision)
language sql
stable
as $$
    select
        cv.candidate_id,
        row_number() over (order by cv.ability_vec_128 <=> p_target)::integer as rank,
        (cv.ability_vec_128 <=> p_target)::double precision as distance
    from public.candidate_vectors cv
    where cv.candidate_id = any(p_candidate_ids)
    order by cv.ability_vec_128 <=> p_target
    limit p_limit;
$$;

create or replace function public.search_candidates_by_vec1024(
    p_target vector(1024),
    p_candidate_ids uuid[],
    p_limit integer,
    p_must_have jsonb default '[]'::jsonb
)
returns table(candidate_id uuid, rank integer, distance double precision, hard_boost numeric)
language sql
stable
as $$
    select
        cv.candidate_id,
        row_number() over (order by cv.ability_vec_1024 <=> p_target)::integer as rank,
        (cv.ability_vec_1024 <=> p_target)::double precision as distance,
        case
            when jsonb_array_length(p_must_have) > 0
             and exists (
                select 1
                from jsonb_array_elements_text(p_must_have) as must_have(skill)
                where cv.profile_data->'verified_skills' ? must_have.skill
             )
            then 0.05000::numeric
            else 0.00000::numeric
        end as hard_boost
    from public.candidate_vectors cv
    where cv.candidate_id = any(p_candidate_ids)
    order by (cv.ability_vec_1024 <=> p_target)
    limit p_limit;
$$;

create or replace function public.sparse_verified_skill_recall(
    p_tags text[],
    p_exclude_candidate_ids uuid[] default '{}',
    p_limit integer default 40
)
returns table(candidate_id uuid, rank integer, sparse_score real)
language sql
stable
as $$
    select
        cv.candidate_id,
        row_number() over (
            order by ts_rank(
                to_tsvector('simple', coalesce(cv.profile_data->>'verified_skills', '')),
                plainto_tsquery('simple', array_to_string(p_tags, ' '))
            ) desc
        )::integer as rank,
        ts_rank(
            to_tsvector('simple', coalesce(cv.profile_data->>'verified_skills', '')),
            plainto_tsquery('simple', array_to_string(p_tags, ' '))
        ) as sparse_score
    from public.candidate_vectors cv
    where not (cv.candidate_id = any(p_exclude_candidate_ids))
      and cv.profile_data->'verified_skills' ?| p_tags
    order by sparse_score desc
    limit p_limit;
$$;

-- ---------------------------------------------------------------------------
-- 6. Smooth migration and dual-write helpers
-- ---------------------------------------------------------------------------

alter table public.candidates
    add column if not exists capability_vector vector(1024),
    add column if not exists profile_data jsonb not null default '{"verified_skills": [], "reranker_payload": ""}'::jsonb,
    add column if not exists last_certified_at timestamptz;

create index if not exists idx_candidates_capability_vector_hnsw
    on public.candidates using hnsw (capability_vector vector_cosine_ops)
    with (m = 16, ef_construction = 64);

create index if not exists idx_candidates_profile_data_gin
    on public.candidates using gin (profile_data jsonb_path_ops);

create or replace function public.sync_candidate_vector_compat()
returns trigger
language plpgsql
as $$
begin
    update public.candidates
    set capability_vector = new.ability_vec_1024,
        profile_data = new.profile_data,
        last_certified_at = new.last_certified_at,
        updated_at = now()
    where id = new.candidate_id;
    return new;
end;
$$;

drop trigger if exists trg_sync_candidate_vector_compat on public.candidate_vectors;
create trigger trg_sync_candidate_vector_compat
after insert or update on public.candidate_vectors
for each row execute function public.sync_candidate_vector_compat();

create or replace function public.deactivate_old_assessment_contributions(
    p_candidate_id uuid,
    p_assessment_id uuid
)
returns void
language sql
as $$
    update public.candidate_ability_contributions
    set is_active = false
    where candidate_id = p_candidate_id
      and assessment_id = p_assessment_id
      and is_active = true;
$$;

-- Migration order:
-- 1. Create taxonomy and ledger tables.
-- 2. Seed ability_library and ability_taxonomy_nodes/edges from migration scripts.
-- 3. Dual-write old scoring outputs into question_ability_scores and aggregates.
-- 4. Backfill candidate_ability_contributions from candidate_subskill_history and dimension scores.
-- 5. Publish candidate_vectors and compatibility columns on candidates.
-- 6. Switch B-side search to job_requirement_profiles + layered RPC.
-- 7. Keep old candidates.skill_vector readable, then deprecate after parity validation.
