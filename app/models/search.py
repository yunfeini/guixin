from pydantic import BaseModel, Field


class RankedCandidate(BaseModel):
    candidate_id: str
    rank: int = Field(ge=1)
    score: float = Field(default=0.0)


class RequirementProfile(BaseModel):
    profile_id: str
    query_text: str
    query_text_clean: str
    extracted_tags: list[str]
    target_vec_32: list[float] = Field(min_length=32, max_length=32)
    target_vec_128: list[float] = Field(min_length=128, max_length=128)
    target_vec_1024: list[float] = Field(min_length=1024, max_length=1024)
    ability_weights: dict[str, float] = Field(default_factory=dict)
    must_have_abilities: list[str] = Field(default_factory=list)
    nice_to_have_abilities: list[str] = Field(default_factory=list)
    llm_parse_payload: dict = Field(default_factory=dict)


class FilterGateResult(BaseModel):
    filters: dict = Field(default_factory=dict)
    eligible_count: int
    dropped_count: int
    applied_in_sql_rpc: bool = True


class RetrievalLogItem(BaseModel):
    stage: str
    input_count: int
    output_count: int
    latency_ms: int
    eliminated_reason: str | None = None


class RerankResult(BaseModel):
    candidate_id: str
    rank: int = Field(ge=1)
    rerank_score: float = Field(ge=0.0, le=1.0)
    decision_reason: str
    missing_abilities: list[str] = Field(default_factory=list)
    strength_abilities: list[str] = Field(default_factory=list)
    risk_flags: list[str] = Field(default_factory=list)


class SearchPipelineRequest(BaseModel):
    query_text: str = Field(
        default="需要一个能在高并发下处理 Redis 分布式死锁的后端，不限语言",
        min_length=2,
        max_length=2000,
    )
    top_k: int = Field(default=3, ge=1, le=20)
    filters: dict = Field(default_factory=dict)


class SearchPipelineResult(BaseModel):
    query_text: str
    requirement_profile: RequirementProfile
    filter_gate: FilterGateResult
    extracted_tags: list[str]
    l1_vec32: list[RankedCandidate]
    l2_vec128: list[RankedCandidate]
    l3_vec1024: list[RankedCandidate]
    sparse_text: list[RankedCandidate]
    fused_top: list[RankedCandidate]
    rerank_payload_fetch_ids: list[str]
    final_top: list[RankedCandidate]
    rerank_results: list[RerankResult]
    retrieval_log: list[RetrievalLogItem]
