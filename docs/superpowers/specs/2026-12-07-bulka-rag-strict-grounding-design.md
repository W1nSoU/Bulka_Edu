# BULKA Радник — Strict Grounding & Anti-Hallucination Design

**Date:** 2026-12-07  
**Scope:** `bot/services/semantic_search.py`, `bot/services/openai_ai.py`, `bot/handlers.py`, `tests/test_remind_topic_hybrid_search.py`, `tests/test_instructions.py`

## Problem Statement
1. **Context pollution:** `hybrid_search_chunks` includes chunks with `vector_score >= 0.18` (and marks `has_relevant_match` at `>= 0.25`). For queries with only a brief mention (e.g. `Planohero`), unrelated instructions (e.g. `Особливості приймання яєць`) leak into the GPT context.
2. **Forced hallucination:** `allow_no_answer_first = not (has_strong_hit and is_topic_search)` and the retry with `allow_no_answer=False` force `gpt-4o-mini` to fabricate rules when the database only contains a passing reference.
3. **Blind instruction attachment & broken citations:** `_extract_used_instruction_ids` falls back to `top1_instruction_ids` and matches substring titles in free-form text, while GPT leaks raw `[Фрагмент N]` markers.
4. **Raw chunk dump on API outage:** `_format_extractive_fallback` dumps raw chunks when OpenAI API fails instead of reporting temporary unavailability.

## Design Decisions
1. **Strict Retrieval Thresholds (`bot/services/semantic_search.py`)**
   - `has_relevant_match`: `is_exact_match` OR `has_partial_exact` OR `lexical_score >= 0.25` OR `(active_q_emb is not None and vector_score >= 0.42)`.
   - Context inclusion for `scored[:TOP_FULL_CHUNKS]`: include only chunks with `is_exact_match`, `has_partial_exact`, `lexical_score >= 0.15`, or `vector_score >= 0.38`.
   - Exact-match noise guard: if at least one chunk in `scored[:TOP_FULL_CHUNKS]` has `is_exact_match`, exclude pure-vector chunks (`lexical_score == 0`, not exact/partial) whose `vector_score < 0.45`.
2. **Structured Outputs Strict Grounding (`bot/services/openai_ai.py`)**
   - Use `gpt-4o-mini` with `temperature=0.0` and JSON Schema `response_format` (`strict: True`):
     - `verdict`: `"answered" | "mention_only" | "no_answer"`
     - `answer_html`: Telegram HTML string (empty when `no_answer`), strictly grounded in provided fragments, zero `[Фрагмент N]` markers.
     - `used_chunk_ids`: array of 1-based integer chunk indices actually used.
     - `used_instruction_ids`: array of integer instruction IDs (positive IDs from `[INST_ID=X]` metadata) actually used.
   - Remove forced retry with `allow_no_answer=False` completely.
   - Remove `top1_instruction_ids` blind fallback: attach original documents **only** when `verdict == "answered"` (or `mention_only` if the model explicitly cites that instruction ID) AND the ID belongs to a chunk in `used_chunk_ids` (validated against `results`).
   - Programmatically strip any stray `[Фрагмент N]` / `[Джерело N]` markers and append a clean deterministic `📚 <b>Джерела:</b>` block built from `used_chunk_ids`.
   - Two-stage flow for `mention_only`: if Stage 1 (user's role) yields `mention_only`, automatically check Stage 2 (network-wide) for a full `"answered"` result; if Stage 2 has `"no_answer"` or no relevant match, return Stage 1's honest `mention_only` response (never fabricate).
   - Structured gap logging: log `WARNING RAG_GAP` with `verdict`, `role`, `query`, `top_score`, and `chunk_count` whenever final result is `not_found` or `mention_only`.
3. **API Unavailable Handling (`bot/services/openai_ai.py`, `bot/handlers.py`)**
   - When OpenAI client is missing or call fails, return `status="unavailable"` with no raw chunk dump and no attached documents.
   - In `bot/handlers.py`, display: `⚠️ <b>BULKA радник</b> тимчасово недоступний, спробуйте пізніше.`
4. **Verification**
   - Update existing hybrid search & instruction tests and add targeted regression tests for `Planohero` + unrelated egg instruction, `mention_only` Stage 1→2 escalation, `no_answer`, deterministic sources block, and API outage.
