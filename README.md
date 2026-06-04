# Guixin L9 Sandbox Framework

This repository is a runnable FastAPI framework for the Guixin L9 dynamic
assessment sandbox. It follows the requested stack:

- Python FastAPI
- Supabase/PostgreSQL service boundary, currently mocked in memory
- OpenAI-compatible DeepSeek Chat Completions client
- L9 dynamic agent pipeline and B-side hybrid retrieval pipeline

The default local mode uses mock LLM outputs so the API can run without a
DeepSeek key. Set `LLM_MOCK_MODE=false` and provide `DEEPSEEK_API_KEY` to call
DeepSeek through the OpenAI-compatible client.

## Structure

```text
app/
  agents/              # Ingestion, Battlefield, X-RAG, Oracle Judge agents
  core/                # Settings
  models/              # Pydantic request/response contracts
  routers/             # FastAPI routers
  services/            # LLM client, orchestrator, mock Supabase, search pipeline
  static/pipeline/     # B-side retrieval pipeline frontend
search_pipeline.py     # Top-level FastAPI app export for the task requirement
```

## Run

```bash
cp .env.example .env
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Open:

- `GET /health`
- `POST /sandbox/runs`
- `GET /sandbox/runs/{run_id}`
- `POST /search/pipeline`
- Swagger docs at `/docs`

## Frontend Usage

The repository includes a static frontend for the B-side hybrid retrieval
pipeline. It is served by the same FastAPI app, so no Node.js install or
separate frontend build is required.

Start the backend from the project root:

```bash
cp .env.example .env
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Then open:

- Pipeline UI: `http://127.0.0.1:8000/pipeline/`
- API docs: `http://127.0.0.1:8000/docs`
（需要等待编译）

On the pipeline page, enter an HR search query and click `发起指令`. The page
calls `POST /search/pipeline` with `top_k=3`, then renders the parser,
sparse/dense recall, RRF fusion, cross-encoder rerank, and final candidate
stages.

The default `.env.example` keeps `LLM_MOCK_MODE=true`, so the frontend can be
used locally without a DeepSeek key. To use real model calls, set
`LLM_MOCK_MODE=false` and configure the DeepSeek variables below.

Because the frontend uses absolute paths such as `/pipeline/app.js` and calls
the backend API through `/search/pipeline`, open it through the FastAPI URL
rather than opening `app/static/pipeline/index.html` directly.

## DeepSeek Configuration

DeepSeek is wired through the official OpenAI Python client:

```env
LLM_MOCK_MODE=false
DEEPSEEK_API_KEY=sk-your-deepseek-key
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-v4-flash
```

The implementation is in `app/services/llm_client.py`. The agents request JSON
mode with `response_format={"type": "json_object"}` and validate every response
through Pydantic.

## Current API Payloads

Create a complete mock sandbox run:

```bash
curl -X POST http://127.0.0.1:8000/sandbox/runs \
  -H 'Content-Type: application/json' \
  -d '{
    "candidate_name": "张三",
    "role_code": "ai_backend_l9",
    "resume_text": "8年后端架构经验，主导 Golang 高并发 RPC 服务、Redis 分布式锁、故障降级和可观测性建设。",
    "selected_abilities": ["Golang", "Redis", "高并发", "分布式锁"],
    "job_description": "需要能设计高并发 AI 后端和处理 Redis 死锁的 L9 架构师",
    "mode": "sandbox_code"
  }'
```

Run the mock B-side retrieval pipeline:

```bash
curl -X POST http://127.0.0.1:8000/search/pipeline \
  -H 'Content-Type: application/json' \
  -d '{
    "query_text": "需要一个能在高并发下处理 Redis 分布式死锁的后端，不限语言",
    "top_k": 3
  }'
```

## Next Build Steps

1. Add SQL migrations for `ability_taxonomy_nodes`, ability ledgers, candidate
   vectors, and requirement profiles.
2. Replace `MockSupabaseRepository` with a real Supabase adapter.
3. Add the four production system prompts as versioned prompt assets.
4. Expand `SearchPipeline` RPC calls into Supabase RPC functions and keep RRF in
   application memory.

## Agent State Machine And Report Schema

- Python-style harness pseudocode:
  `docs/agent_state_machine_pseudocode.py`
- Frontend certification report JSON Schema:
  `schemas/geek_certification_report.schema.json`
- Dynamic mock report generator:
  `python scripts/generate_mock_cert_report.py`
- Generated mock report:
  `mock_outputs/geek_certification_report.mock.json`

Optional strict validation if `jsonschema` is installed:

```bash
python -c "import json, jsonschema; jsonschema.validate(json.load(open('mock_outputs/geek_certification_report.mock.json')), json.load(open('schemas/geek_certification_report.schema.json')))"
```
