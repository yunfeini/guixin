# 归心 L9 旧 DDL 架构审查与重构结论

## 范围说明

题面称附件包含 51 张老表 DDL；当前 `schema.md` 实际检测到 `49` 个 `create table` 声明。以下审查以当前文件为准，并覆盖其中与出题、评分、候选人画像、向量检索和 B 端搜索相关的核心表。

## 旧架构系统性缺陷

1. 能力体系不是 1024 原子能力库  
   旧库以 `dimensions`、`sub_skills`、`dimension_skill_rel` 为主轴，粒度不稳定，且 `sub_skills.vector_index` 只是可选整数，不等价于锁死的 1024 原子能力。B 端搜索如果依赖动态字符串或旧 sub_skill 名称，会出现同义词漂移、能力合并错误和跨岗位不可比。

2. 题目仍是静态题库中心  
   `question_bank` 只有静态题干、答案、选项和单个 `sub_skill_id`。动态出题产生的私有 RPC 框架、残缺工程、X-RAG 注入和追问链路没有稳定题目实例主键，也没有一题多能力权重绑定。

3. 评分是结果态快照，不是可回放账本  
   `candidate_current_skills`、`candidate_dimension_scores`、`candidate_subskill_history` 能记录部分结果，但不能回答“某个能力分数来自哪道题、哪个战役、哪个 X-RAG 追问、哪个证据”。重做 assessment 时也缺少版本化贡献替换机制，容易重复累计旧贡献。

4. 候选人向量语义混杂  
   `candidates.skill_vector`、`assessment_embedding`、`resume_embedding` 都是 `extensions.vector null`，缺少维度约束和语义边界。`skill_vector` 不明确是简历向量、评分向量还是能力向量，难以支撑 L9 的 1024 维能力确权。

5. 高维检索路径不适合亿级候选人  
   旧库直接在 `candidates` 上建立多个 HNSW 索引。候选人主表还包含身份、偏好、薪资、隐私池、余额等高频更新字段，向量索引与业务写入耦合，亿级规模下会放大索引维护成本、VACUUM 压力和冷热数据混杂问题。

6. 1024 维稀疏向量存在召回精度风险  
   大多数候选人只会被验证 20-50 个原子能力。若直接对稀疏 1024 维向量做全库粗召回，容易受维度诅咒影响。正确路径应是 32 维粗召回、128 维中召回、1024 维精召回。

7. JSONB 资产没有形成检索弹药契约  
   多个表有 JSONB 字段，例如 `final_report_structured`、`question_evaluations`、`skills_assessed`，但没有强制 `verified_skills` 和 `reranker_payload` 的结构，也没有清晰 GIN/FTS 索引用于 BM25 sidecar。

8. B 端搜索请求不能重放  
   旧库缺少 `job_requirement_profiles`、`search_sessions`、`search_candidate_scores`。企业输入的自然语言、目标向量、硬标签、过滤条件、每层召回数量、RRF 分数和 rerank 解释无法固化，线上无法灰度对比与排错。

9. X-RAG 调度存在 token storm 风险  
   如果按 IDE 原始 Diff 逐条触发 LLM 追问，候选人频繁保存或格式化会造成 API 请求风暴。旧 schema 没有 checkpoint、debounce、followup cap 或 battle log 的结构化落点。

10. 缺少时间衰减和证据置信度  
   技术能力有半衰期。旧表记录分数更新时间，但搜索公式没有显式引入 `last_certified_at` 与 time-decay，也没有把证据数量、证据强度、grader_version 作为召回或解释因素。

## 新版 DDL 文件

重构后的 Supabase PostgreSQL DDL 已输出到：

`sql/001_l9_refactor.sql`

该 DDL 明确覆盖：

- `ability_library`：锁死 1-1024 原子能力。
- `ability_taxonomy_nodes` / `ability_taxonomy_edges`：32/128/1024 三层能力树和加权汇聚。
- `role_schemas`：岗位 6 大维度、原子能力权重和 `role_blueprint`。
- `assessment_question_instances`：动态生成题目的稳定实例。
- `question_ability_bindings`：一题多能力权重绑定。
- `question_ability_scores`：单题单能力原始账本。
- `assessment_ability_aggregates`：单场 assessment 聚合。
- `candidate_ability_contributions`：跨测试贡献版本，支持重做。
- `candidate_ability_snapshots`：候选人当前能力快照。
- `candidate_vectors`：32/128/1024 三层候选人向量和 `profile_data`。
- `job_requirement_profiles`：B 端需求固化。
- `search_sessions` / `search_candidate_scores`：搜索重放和解释。

## 索引与检索设计

1. HNSW  
   `candidate_vectors` 分别建立：
   - `ability_vec_32 vector_cosine_ops`
   - `ability_vec_128 vector_cosine_ops`
   - `ability_vec_1024 vector_cosine_ops`

2. JSONB / FTS  
   - `profile_data jsonb_path_ops`
   - `profile_data->verified_skills` GIN
   - `reranker_payload` simple FTS GIN

3. B 端 RPC  
   DDL 提供：
   - `search_candidates_by_vec32`
   - `search_candidates_by_vec128`
   - `search_candidates_by_vec1024`
   - `sparse_verified_skill_recall`

4. 检索路线  
   `Filter Gate -> L1 32维 -> L2 128维 -> L3 1024维 + must-have -> Sparse Sidecar -> RRF -> payload fetch -> Cross-Encoder rerank`

## 平滑迁移逻辑

1. 先建新表，不切线上读路径。  
2. 迁移脚本写入 `ability_library` 和 taxonomy。  
3. 新评分链路双写旧表与新账本表。  
4. 历史数据从 `candidate_subskill_history`、`candidate_dimension_scores` 回填到 `candidate_ability_contributions`。  
5. 重算 `candidate_ability_snapshots` 和 `candidate_vectors`。  
6. 使用触发器 `trg_sync_candidate_vector_compat` 同步 `candidate_vectors` 到 `candidates.capability_vector/profile_data`，保持兼容。  
7. B 端搜索先灰度走新 `job_requirement_profiles + layered RPC`，对比旧搜索命中和转化。  
8. 稳定后降级旧 `candidates.skill_vector` 为兼容字段，再逐步废弃。

