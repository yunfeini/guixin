# 出题与检索重构设计要求映射

## 硬性纪律

- 禁止 Elasticsearch：当前实现只保留 PostgreSQL/Supabase RPC 边界，检索 Mock 不引入外部搜索引擎。
- 禁止动态字符串能力匹配：`RoleSchema.abilities` 使用固定 `atom_id`，Agent 输出经过 Pydantic 校验。
- 废弃静态题库主路径：Battlefield 使用 `role_blueprint` 元模板生成私有战役，`question_bank` 只作为 SQL 兼容来源。

## C 端出题与确权

1. `ability_library` 1024 原子能力：
   - SQL: `sql/001_l9_refactor.sql`
   - Runtime: `RoleAbility.atom_id` 约束 `1..1024`

2. `role_schemas` 六大维度和原子映射：
   - Runtime: `MockSupabaseRepository.default_role_schema`
   - 包含 `version_status="locked"` 和 `role_blueprint`

3. Ingestion:
   - 输入简历、自选能力、role_schema
   - 输出 `CandidateDNA.target_atom_ids`
   - prompt 明确禁止库外能力和幻觉

4. Battlefield:
   - 从 `role_blueprint` 生成私有 RPC 残卷或 PRD 战役
   - 输出 `ability_weights`
   - 不生成八股题

5. X-RAG:
   - 输出 websocket policy、followups、circuit_breakers
   - 使用 debounce/checkpoint，不按原始 diff 频次调用模型

6. Oracle Judge:
   - 输出三位一体资产：
     - `capability_vector_1024`
     - `profile_data.verified_skills`
     - `profile_data.reranker_payload`
   - 只允许 battlefield 绑定过的 atom_id 进入 `vector_updates`

## B 端检索

1. Query Parser:
   - `create_requirement_profile` 固化 `RequirementProfile`
   - 生成 `target_vec_32/128/1024`
   - 保存 `ability_weights/must_have/nice_to_have`

2. Filter Gate:
   - `filter_gate` 模拟 SQL/RPC 硬过滤
   - 输出 eligible/dropped 和过滤原因

3. L1/L2/L3:
   - L1: `search_candidates_by_vec32`
   - L2: `search_candidates_by_vec128`
   - L3: `search_candidates_by_vec1024`
   - L3 包含 must-have hard boost / hard drop

4. Sparse Text Sidecar:
   - `sparse_text_recall_sidecar` 只补充 L1/L2 未覆盖候选人
   - 避免文本召回主导排名

5. RRF:
   - `weighted_rrf`
   - 在后端内存融合
   - 阶段名标记为 `RRF.backend_memory_no_llm`
   - 只融合 rank，不拉 payload

6. Rerank:
   - RRF 后通过 `fetch_reranker_payloads` 拉取 payload
   - `rerank` 输出 `RerankResult`
   - 返回 `decision_reason/missing_abilities/strength_abilities/risk_flags`

## 数据账本与迁移

SQL 草案覆盖：

- `assessment_question_instances`
- `question_ability_bindings`
- `question_ability_scores`
- `assessment_ability_aggregates`
- `candidate_ability_contributions`
- `candidate_ability_snapshots`
- `candidate_vectors`
- `job_requirement_profiles`
- `search_sessions`
- `search_candidate_scores`

## 验收

系统测试覆盖：

- Agent 状态流和持久化
- atom_id 范围约束
- X-RAG 防 token storm
- 分层检索与 RRF
- requirement profile 固化
- sidecar 补漏边界
- rerank payload 拉取边界
- 报告和 SQL 关键表结构

