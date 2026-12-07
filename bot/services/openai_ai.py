"""
OpenAI GPT service для AI-наставника навчальної платформи BULKA.

Завантажує ВСІ матеріали ролі як контекст і надає цілісні відповіді
на питання стажерів та працівників.
"""

from __future__ import annotations

import asyncio
import html
import json
import os
import re
from typing import List, Optional

from bot.services.logger import get_logger
from bot.utils.message_utils import sanitize_telegram_html
from database import DB_PATH

logger = get_logger()

_client = None


def _get_api_key() -> str:
    # Спочатку з config, потім напряму з env
    try:
        from bot.config import OPENAI_API_KEY
        if OPENAI_API_KEY:
            return OPENAI_API_KEY
    except ImportError:
        pass
    return os.getenv("OPENAI_API_KEY", "")


def is_openai_configured() -> bool:
    """Перевіряє чи налаштований OpenAI API ключ."""
    return bool(_get_api_key())


def get_client():
    """Повертає AsyncOpenAI клієнт (lazy init)."""
    global _client
    key = _get_api_key()
    if not key:
        return None
    if _client is None:
        try:
            from openai import AsyncOpenAI
            _client = AsyncOpenAI(api_key=key)
            logger.info("OpenAI client initialized successfully")
        except ImportError:
            logger.error("openai package not installed. Run: pip install openai")
            return None
    return _client


async def generate_material_summary(
    content: str,
    role: str = "",
    day: int = 1,
    title: str = ""
) -> Optional[str]:
    """
    Генерує короткий, але інформативний зміст/паспорт матеріалу для семантичного індексу.
    Використовує gpt-4o-mini.
    """
    client = get_client()
    if not client or not content or len(content.strip()) < 20:
        return None

    # Якщо контент нереально довгий (понад 100k символів), беремо до 80k символів
    trimmed_content = content[:80000]

    system_prompt = (
        "Ти — експерт-методист навчальних програм компанії BULKA.\n"
        "Твоє завдання — уважно прочитати наданий навчальний матеріал і скласти детальний, "
        "але компактний список тем, процесів, правил, чек-листів та інструкцій, які в ньому розглядаються.\n\n"
        "Вимоги до опису:\n"
        "• Виділи 4-8 головних блоків/тем\n"
        "• Вкажи конкретні терміни, процедури та обов'язки (наприклад: відкриття зміни, прийом товару, касова дисципліна, санітарні норми)\n"
        "• Коротко перелічи, на які практичні питання працівника цей матеріал дає відповідь\n"
        "• Обсяг: приблизно 100-200 слів. Формат: чіткі тези (буліти)\n"
        "• Мова: українська"
    )

    user_prompt = (
        f"Посада: {role}\n"
        f"День навчання: {day}\n"
        f"Попередня назва: {title}\n\n"
        f"Текст навчального матеріалу:\n{trimmed_content}"
    )

    try:
        response = await client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            temperature=0.2,
            max_tokens=400,
            timeout=30.0,
        )
        summary = response.choices[0].message.content
        return summary.strip() if summary else None
    except Exception as e:
        logger.error(f"Error generating material summary (role={role}, day={day}): {e}")
        return None


async def backfill_materials_summaries_background():
    """
    Безпечний фоновий процес:
    Знаходить усі матеріали без `summary` і генерує їх по черзі з паузами.
    Не блокує запуск бота, не перевантажує OpenAI API.
    """
    if not is_openai_configured():
        logger.info("[AI Summary Worker] OpenAI key not configured yet, backfill skipped.")
        return

    from database.materials import get_materials_without_summary, update_material_summary

    try:
        missing = await get_materials_without_summary()
        if not missing:
            logger.info("[AI Summary Worker] Всі матеріали вже мають актуальні summary ✅")
            return

        total = len(missing)
        logger.info(f"[AI Summary Worker] Знайдено {total} матеріалів без summary. Починаю чергову генерацію...")

        for idx, mat in enumerate(missing, 1):
            mat_id = mat.get("id")
            role = mat.get("role", "")
            day = mat.get("day", 1)
            title = mat.get("title") or ""
            content = mat.get("content") or ""

            logger.info(f"[AI Summary Worker] ({idx}/{total}) Генерація summary: ID={mat_id}, Роль='{role}', День={day}...")
            summary = await generate_material_summary(content=content, role=role, day=day, title=title)

            if summary:
                await update_material_summary(mat_id, summary)
                logger.info(f"[AI Summary Worker] ({idx}/{total}) Успішно збережено summary для ID={mat_id}")
            else:
                logger.warning(f"[AI Summary Worker] ({idx}/{total}) Не вдалося згенерувати summary для ID={mat_id}")

            # Пауза 1 секунда між матеріалами, щоб не перевищити Rate Limits
            await asyncio.sleep(1.0)

        logger.info("[AI Summary Worker] Почергова генерація summary успішно завершена! 🎉")

    except asyncio.CancelledError:
        logger.info("[AI Summary Worker] Фонова генерація summary зупинена.")
    except Exception as e:
        logger.error(f"[AI Summary Worker] Помилка у фоновому процесі генерації summary: {e}", exc_info=True)


NO_ANSWER_MARKER = "__NO_ANSWER_IN_MATERIALS__"
NETWORK_FALLBACK_NOTE = (
    "<i>ℹ️ У матеріалах твоєї посади повної відповіді не знайдено, "
    "тому я перевірив інструкції всієї мережі:</i>\n\n"
)

_RAG_RESPONSE_SCHEMA = {
    "type": "json_schema",
    "json_schema": {
        "name": "bulka_rag_answer",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "verdict": {
                    "type": "string",
                    "enum": ["answered", "mention_only", "no_answer"],
                },
                "answer_html": {"type": "string"},
                "used_chunk_ids": {
                    "type": "array",
                    "items": {"type": "integer"},
                },
                "used_instruction_ids": {
                    "type": "array",
                    "items": {"type": "integer"},
                },
            },
            "required": ["verdict", "answer_html", "used_chunk_ids", "used_instruction_ids"],
            "additionalProperties": False,
        },
    },
}

_STRAY_FRAGMENT_RE = re.compile(
    r"\s*\[(?:Фрагмент|Джерело|Fragment|Source)\s*#?\d+(?:\s*,\s*#?\d+)*\]",
    re.IGNORECASE,
)
_STRAY_INST_TAG_RE = re.compile(r"\s*\[INST_ID=\d+\]", re.IGNORECASE)


def _format_gpt_telegram_html(raw_text: str) -> str:
    """Converts any leftover Markdown bolding/headings, strips stray fragment tags, and sanitizes Telegram HTML."""
    text = (raw_text or "").strip()
    text = _STRAY_FRAGMENT_RE.sub("", text)
    text = _STRAY_INST_TAG_RE.sub("", text)
    text = re.sub(r"(?m)^#{1,6}\s+(.+)$", r"<b>\1</b>", text)
    text = re.sub(r"\*\*([^\n*]+?)\*\*", r"<b>\1</b>", text)
    return sanitize_telegram_html(text)


def _chunk_instruction_ids(item: dict) -> list[int]:
    """Extracts positive instruction IDs associated with a single retrieved chunk."""
    ids: list[int] = []
    for src in item.get("sources") or []:
        try:
            day_val = int(src.get("day") or 0)
            mat_id = int(src.get("material_id") or 0)
        except (TypeError, ValueError):
            continue
        if day_val == 0 and mat_id < 0:
            inst_id = abs(mat_id)
            if inst_id not in ids:
                ids.append(inst_id)
    return ids


def _build_chunks_context(results: list[dict]) -> str:
    blocks: list[str] = []
    for idx, item in enumerate(results, 1):
        label = item.get("sources_label") or "Загальні матеріали"
        excerpt = (item.get("excerpt") or "").strip()
        if not excerpt:
            continue
        inst_ids = _chunk_instruction_ids(item)
        inst_meta = f" | INST_ID={','.join(str(i) for i in inst_ids)}" if inst_ids else ""
        blocks.append(f"[Фрагмент #{idx} | Джерело: {label}{inst_meta}]\n{excerpt}")
    return "\n\n---\n\n".join(blocks)


def _format_sources_footer(results: list[dict], used_chunk_ids: list[int]) -> str:
    """Builds a deterministic Telegram HTML sources block strictly from validated used_chunk_ids."""
    labels: list[str] = []
    for cid in used_chunk_ids:
        if 1 <= cid <= len(results):
            lbl = (results[cid - 1].get("sources_label") or "").strip()
            if lbl and lbl not in labels:
                labels.append(lbl)
    if not labels:
        return ""
    lines = ["", "📚 <b>Джерела:</b>"]
    for lbl in labels:
        lines.append(f"• {html.escape(lbl)}")
    return "\n".join(lines)


def _validate_used_instruction_ids(
    results: list[dict],
    used_chunk_ids: list[int],
    requested_inst_ids: list[int],
) -> list[int]:
    """Allows attaching an original instruction ONLY if it belongs to a validated used chunk."""
    if not requested_inst_ids or not results or not used_chunk_ids:
        return []
    allowed_ids: set[int] = set()
    for cid in used_chunk_ids:
        if 1 <= cid <= len(results):
            allowed_ids.update(_chunk_instruction_ids(results[cid - 1]))
    validated: list[int] = []
    for raw_id in requested_inst_ids:
        try:
            iid = abs(int(raw_id))
        except (TypeError, ValueError):
            continue
        if iid in allowed_ids and iid not in validated:
            validated.append(iid)
    return validated


def _log_rag_gap(
    verdict: str,
    question: str,
    role_filter: Optional[str],
    results: list[dict],
    user_id: Optional[int] = None,
) -> None:
    """Logs unanswered or mention-only queries so admins can spot missing instructions in the knowledge base."""
    top_score = round(float(results[0].get("score") or 0.0), 4) if results else 0.0
    top_vec = round(float(results[0].get("vector_score") or 0.0), 4) if results else 0.0
    logger.warning(
        f"RAG_GAP verdict={verdict} user={user_id} role='{role_filter or 'ALL'}' "
        f"chunks={len(results)} top_score={top_score} top_vec={top_vec} "
        f"query='{question[:120]}'"
    )


def _parse_structured_rag_response(raw_content: str, results: list[dict]) -> Optional[dict]:
    """Parses JSON Structured Output from GPT, with safe handling for legacy NO_ANSWER_MARKER."""
    raw = (raw_content or "").strip()
    if not raw or NO_ANSWER_MARKER in raw:
        return {
            "verdict": "no_answer",
            "answer_html": "",
            "used_chunk_ids": [],
            "used_instruction_ids": [],
        }

    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None

    if not isinstance(data, dict):
        return None

    verdict = str(data.get("verdict") or "no_answer").strip()
    if verdict not in ("answered", "mention_only", "no_answer"):
        verdict = "no_answer"

    raw_chunk_ids = data.get("used_chunk_ids") or []
    valid_chunk_ids: list[int] = []
    for cid in raw_chunk_ids:
        try:
            c_int = int(cid)
        except (TypeError, ValueError):
            continue
        if 1 <= c_int <= len(results) and c_int not in valid_chunk_ids:
            valid_chunk_ids.append(c_int)

    raw_inst_ids = data.get("used_instruction_ids") or []
    valid_inst_ids = _validate_used_instruction_ids(results, valid_chunk_ids, raw_inst_ids)

    answer_html = _format_gpt_telegram_html(str(data.get("answer_html") or ""))

    # Strict grounding guard: if the model claims answered/mention_only but cited 0 valid chunks or empty text, reject.
    if verdict in ("answered", "mention_only") and (not valid_chunk_ids or not answer_html):
        return {
            "verdict": "no_answer",
            "answer_html": "",
            "used_chunk_ids": [],
            "used_instruction_ids": [],
        }

    return {
        "verdict": verdict,
        "answer_html": answer_html,
        "used_chunk_ids": valid_chunk_ids,
        "used_instruction_ids": valid_inst_ids,
    }


async def _synthesize_answer_from_chunks(
    question: str,
    results: list[dict],
    role_label: str,
    is_network_wide: bool,
    user_id: Optional[int] = None,
    client=None,
    term_hints: Optional[list[str]] = None,
) -> tuple[Optional[dict], bool]:
    """
    Calls gpt-4o-mini with temperature=0.0 and Structured Outputs (strict JSON schema).

    Returns (structured_payload_or_none, gpt_was_available).
    """
    active_client = client if client is not None else get_client()
    if not active_client:
        return None, False

    context = _build_chunks_context(results)
    if not context:
        return {
            "verdict": "no_answer",
            "answer_html": "",
            "used_chunk_ids": [],
            "used_instruction_ids": [],
        }, True

    instruction_chunks = 0
    instruction_sources: list[str] = []
    for item in results:
        if _chunk_instruction_ids(item):
            instruction_chunks += 1
            lbl = (item.get("sources_label") or "").strip()
            if lbl and lbl not in instruction_sources:
                instruction_sources.append(lbl)

    terminology_note = (
        f"• Термінологія мережі BULKA для цього запиту: {' '.join(term_hints)}\n"
        if term_hints
        else ""
    )

    system_prompt = (
        "Ти — BULKA радник, суворо фактологічний помічник навчальної платформи мережі пекарень BULKA.\n"
        "Твоє завдання — відповідати ВИКЛЮЧНО на основі фактів, які прямо написані в наданих нижче фрагментах.\n\n"
        "СУВОРІ ПРАВИЛА ПРОТИ ВИГАДУВАНЬ:\n"
        "1. КАТЕГОРИЧНО ЗАБОРОНЕНО додавати будь-які знання ззовні, здогадки або типові описи програм/процесів, "
        "якщо їх немає прямо в тексті фрагментів.\n"
        "2. Класифікуй результат у поле `verdict`:\n"
        "   • `answered` — у фрагментах є реальні правила, кроки, інструкції або конкретні факти, що відповідають на запит.\n"
        "   • `mention_only` — запитуваний термін/програма лише побіжно згадані в тексті (наприклад, лише назва файлу, "
        "кількість слайдів чи пункт плану), але самої інструкції / правил / деталей у фрагментах НЕМАЄ. "
        "У такому разі в `answer_html` чесно напиши ТІЛЬКИ те, що реально згадано, і прямо вкажи, що самої інструкції "
        "в текстовій базі немає. НЕ вигадуй жодного пункту про те, що нібито міститься в цій інструкції!\n"
        "   • `no_answer` — фрагменти не містять релевантної інформації за запитом. Поверни порожній `answer_html` і порожні масиви.\n"
        "3. У `used_chunk_ids` вкажи ТІЛЬКИ номери фрагментів (числа після `#`), факти з яких ти реально використав. "
        "Ніколи не включай нерелевантні фрагменти.\n"
        "4. У `used_instruction_ids` вкажи ТІЛЬКИ числа з `INST_ID=...` тих інструкцій, які безпосередньо відповідають "
        "на запит і на які ти спирався. Якщо інструкція іншої тематики — НЕ включай її!\n"
        "5. НЕ вставляй у текст `answer_html` посилання виду [Фрагмент N], [Джерело N] або [INST_ID=...] — "
        "блок джерел система додасть автоматично на основі `used_chunk_ids`.\n"
        f"{terminology_note}"
        "6. Форматування `answer_html`: ТІЛЬКИ валідні Telegram HTML-теги (<b>, <i>, <code>, <blockquote>). "
        "Заборонено <ul>, <ol>, <li>, <p>, <br>, <h1>-<h6> та Markdown (** або #). Для списків використовуй '• ' з нового рядка.\n\n"
        f"Фрагменти ({role_label}):\n\n"
        f"{context}"
    )

    user_prompt = (
        f"Запит користувача: «{question}»\n"
        "Проаналізуй фрагменти, обери чесний verdict та сформуй JSON-відповідь суворо за текстом джерел."
    )

    logger.info(
        f"GPT tutor call: user={user_id}, scope='{role_label}', "
        f"chunks={len(results)}, instruction_chunks={instruction_chunks}, "
        f"instruction_sources={instruction_sources}, context_len={len(context)}, "
        f"question='{question[:80]}...'"
    )

    try:
        create_kwargs = {
            "model": "gpt-4o-mini",
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "max_tokens": 1800,
            "temperature": 0.0,
            "timeout": 35.0,
            "response_format": _RAG_RESPONSE_SCHEMA,
        }
        try:
            response = await active_client.chat.completions.create(**create_kwargs)
        except TypeError:
            create_kwargs.pop("response_format", None)
            response = await active_client.chat.completions.create(**create_kwargs)

        raw_answer = (response.choices[0].message.content or "").strip()
        usage = getattr(response, "usage", None)
        if usage is not None:
            logger.info(
                f"GPT tutor success: user={user_id}, "
                f"prompt_tokens={usage.prompt_tokens}, "
                f"completion_tokens={usage.completion_tokens}, "
                f"total_tokens={usage.total_tokens}"
            )

        parsed = _parse_structured_rag_response(raw_answer, results)
        if parsed is None:
            logger.warning(f"GPT tutor returned non-JSON response (user={user_id}): {raw_answer[:120]}")
            return None, False
        return parsed, True
    except Exception as e:
        logger.error(f"OpenAI GPT tutor error (user={user_id}): {e}")
        return None, False


def _extract_used_instruction_ids(results: list[dict], answer_text: str) -> list[int]:
    """
    Legacy helper retained for compatibility: matches ONLY explicitly named instructions in text
    with NO blind top-1 fallback.
    """
    if not results or not answer_text:
        return []

    candidates_by_id: dict[int, tuple[str, str]] = {}
    ordered_ids: list[int] = []

    for item in results:
        for src in item.get("sources") or []:
            try:
                day_val = int(src.get("day") or 0)
                mat_id = int(src.get("material_id") or 0)
            except (TypeError, ValueError):
                continue
            if day_val != 0 or mat_id >= 0:
                continue

            inst_id = abs(mat_id)
            raw_title = (src.get("title") or src.get("display_role") or "").strip()
            clean_title = (
                raw_title[len("Інструкція:") :].strip()
                if raw_title.startswith("Інструкція:")
                else raw_title
            )
            if inst_id not in candidates_by_id:
                candidates_by_id[inst_id] = (raw_title, clean_title)
                ordered_ids.append(inst_id)

    if not ordered_ids:
        return []

    normalized_answer = re.sub(r"\s+", " ", html.unescape(answer_text)).strip().lower()
    matched_ids: list[int] = []
    for inst_id in ordered_ids:
        raw_title, clean_title = candidates_by_id[inst_id]
        raw_norm = re.sub(r"\s+", " ", raw_title).strip().lower()
        clean_norm = re.sub(r"\s+", " ", clean_title).strip().lower()
        if (raw_norm and raw_norm in normalized_answer) or (
            len(clean_norm) >= 3 and clean_norm in normalized_answer
        ):
            matched_ids.append(inst_id)

    return matched_ids


def _build_ok_response(
    parsed: dict,
    results: list[dict],
    used_network_fallback: bool,
) -> dict:
    footer = _format_sources_footer(results, parsed["used_chunk_ids"])
    body = f"{parsed['answer_html']}{footer}" if footer else parsed["answer_html"]
    final_text = f"{NETWORK_FALLBACK_NOTE}{body}" if used_network_fallback else body
    return {
        "status": "ok",
        "verdict": parsed["verdict"],
        "text": final_text,
        "used_network_fallback": used_network_fallback,
        "used_gpt": True,
        "matches": results,
        "used_chunk_ids": parsed["used_chunk_ids"],
        "used_instruction_ids": parsed["used_instruction_ids"],
    }


def _not_found_response(used_network_fallback: bool = False, used_gpt: bool = False) -> dict:
    return {
        "status": "not_found",
        "verdict": "no_answer",
        "text": "",
        "used_network_fallback": used_network_fallback,
        "used_gpt": used_gpt,
        "matches": [],
        "used_chunk_ids": [],
        "used_instruction_ids": [],
    }


def _unavailable_response(used_network_fallback: bool = False) -> dict:
    return {
        "status": "unavailable",
        "verdict": "unavailable",
        "text": "",
        "used_network_fallback": used_network_fallback,
        "used_gpt": False,
        "matches": [],
        "used_chunk_ids": [],
        "used_instruction_ids": [],
    }


async def answer_remind_topic(
    question: str,
    role_filter: Optional[str] = None,
    user_id: Optional[int] = None,
    db_path: str = DB_PATH,
    client=None,
) -> dict:
    """
    2-Stage hybrid retrieval + strict Structured Outputs GPT synthesis for 'Нагадати тему':
      - Global search (`role_filter is None`): searches all network chunks directly.
      - Role search (`role_filter` set):
          Stage 1 searches strictly role (+ 'ALL').
          Stage 2 searches across the whole network if Stage 1 has 0 chunks,
          no relevant matches, `no_answer`, or only `mention_only` (to check if a full instruction
          exists elsewhere in the network).
      - Never forces hallucination (`allow_no_answer=False` removed) and never dumps raw chunks
        when OpenAI API is unavailable (returns `status="unavailable"`).
    """
    from bot.services.semantic_search import hybrid_search_chunks, sanitize_search_query

    clean_question = sanitize_search_query(question)
    if not clean_question:
        return _not_found_response(used_network_fallback=False, used_gpt=False)

    # --- Global mode ("Всі посади") ---
    if not role_filter:
        global_res = await hybrid_search_chunks(
            query=clean_question,
            role_filter=None,
            scope="global",
            db_path=db_path,
            client=client,
        )
        if not global_res["results"] or not global_res["has_relevant_match"]:
            _log_rag_gap("no_answer", clean_question, None, global_res["results"], user_id=user_id)
            return _not_found_response(used_network_fallback=False, used_gpt=False)

        parsed, gpt_ok = await _synthesize_answer_from_chunks(
            question=clean_question,
            results=global_res["results"],
            role_label="усіх посад мережі",
            is_network_wide=True,
            user_id=user_id,
            client=client,
            term_hints=global_res.get("term_hints") or None,
        )
        if not gpt_ok or parsed is None:
            return _unavailable_response(used_network_fallback=False)
        if parsed["verdict"] == "no_answer":
            _log_rag_gap("no_answer", clean_question, None, global_res["results"], user_id=user_id)
            return _not_found_response(used_network_fallback=False, used_gpt=True)
        if parsed["verdict"] == "mention_only":
            _log_rag_gap("mention_only", clean_question, None, global_res["results"], user_id=user_id)
        return _build_ok_response(parsed, global_res["results"], used_network_fallback=False)

    # --- Stage 1: User's own role (+ 'ALL') ---
    stage1_res = await hybrid_search_chunks(
        query=clean_question,
        role_filter=role_filter,
        scope="role",
        db_path=db_path,
        client=client,
    )

    inspected_hashes: Optional[set[str]] = None
    stage1_mention_only: Optional[dict] = None

    if stage1_res["scoped_chunk_count"] > 0 and stage1_res["has_relevant_match"] and stage1_res["results"]:
        parsed_s1, gpt_ok = await _synthesize_answer_from_chunks(
            question=clean_question,
            results=stage1_res["results"],
            role_label=role_filter,
            is_network_wide=False,
            user_id=user_id,
            client=client,
            term_hints=stage1_res.get("term_hints") or None,
        )
        if not gpt_ok or parsed_s1 is None:
            return _unavailable_response(used_network_fallback=False)
        if parsed_s1["verdict"] == "answered":
            return _build_ok_response(parsed_s1, stage1_res["results"], used_network_fallback=False)
        if parsed_s1["verdict"] == "mention_only":
            stage1_mention_only = _build_ok_response(
                parsed_s1, stage1_res["results"], used_network_fallback=False
            )
        inspected_hashes = {r["chunk_hash"] for r in stage1_res["results"]}

    # --- Stage 2: Cross-role network fallback ---
    stage2_res = await hybrid_search_chunks(
        query=clean_question,
        role_filter=None,
        scope="network_fallback",
        exclude_hashes=inspected_hashes,
        db_path=db_path,
        client=client,
    )
    if not stage2_res["results"] or not stage2_res["has_relevant_match"]:
        if stage1_mention_only is not None:
            _log_rag_gap("mention_only", clean_question, role_filter, stage1_res["results"], user_id=user_id)
            return stage1_mention_only
        _log_rag_gap("no_answer", clean_question, role_filter, stage2_res["results"], user_id=user_id)
        return _not_found_response(used_network_fallback=True, used_gpt=False)

    parsed_s2, gpt_ok = await _synthesize_answer_from_chunks(
        question=clean_question,
        results=stage2_res["results"],
        role_label="усієї мережі",
        is_network_wide=True,
        user_id=user_id,
        client=client,
        term_hints=stage2_res.get("term_hints") or None,
    )
    if not gpt_ok or parsed_s2 is None:
        if stage1_mention_only is not None:
            _log_rag_gap("mention_only", clean_question, role_filter, stage1_res["results"], user_id=user_id)
            return stage1_mention_only
        return _unavailable_response(used_network_fallback=True)

    if parsed_s2["verdict"] == "answered":
        return _build_ok_response(parsed_s2, stage2_res["results"], used_network_fallback=True)

    if stage1_mention_only is not None:
        _log_rag_gap("mention_only", clean_question, role_filter, stage1_res["results"], user_id=user_id)
        return stage1_mention_only

    if parsed_s2["verdict"] == "mention_only":
        _log_rag_gap("mention_only", clean_question, role_filter, stage2_res["results"], user_id=user_id)
        return _build_ok_response(parsed_s2, stage2_res["results"], used_network_fallback=True)

    _log_rag_gap("no_answer", clean_question, role_filter, stage2_res["results"], user_id=user_id)
    return _not_found_response(used_network_fallback=True, used_gpt=True)


async def ask_gpt_tutor(
    question: str,
    all_materials: list[dict],
    role: str,
    user_id: int | None = None,
) -> Optional[str]:
    """Compatibility wrapper delegating to 2-stage hybrid answer_remind_topic."""
    normalized_role = None if (not role or role == "загальна") else role
    res = await answer_remind_topic(question=question, role_filter=normalized_role, user_id=user_id)
    if res["status"] == "ok":
        return res["text"]
    return None


async def improve_news_text_with_gpt(original_text: str) -> Optional[str]:
    """
    Покращує текст корпоративної новини мережі BULKA за допомогою gpt-4o-mini:
    - Зберігає фактологічну суть, дати та деталі.
    - Робить текст мотивуючим, доброзичливим, легкочитним та структурованим.
    - Додає доречні емодзі та форматує за допомогою валідного Telegram HTML (<b>, <i>).
    - Не додає зайвих коментарів і не додає хештеги.
    """
    client = get_client()
    if not client or not original_text:
        return None

    system_prompt = (
        "Ти — професійний корпоративний редактор та копірайтер мережі пекарень BULKA.\n"
        "Твоє завдання — вдосконалити текст новини/оголошення для внутрішньої розсилки співробітникам компанії.\n\n"
        "Правила редагування:\n"
        "1. Збережи абсолютно всі факти, дати, цифри, терміни та суть оригінального повідомлення.\n"
        "2. Зроби формулювання чіткими, приємними, надихаючими та структурованими (використовуй абзаци або пункти списку).\n"
        "3. Додай доречні емодзі для візуальних акцентів (🍞, 🥐, ✨, 📢, 💡, 📍 тощо).\n"
        "4. Використовуй тільки валідні Telegram HTML-теги: <b>жирний</b>, <i>курсив</i>, <code>код</code>, <a href=\"...\">текст</a>. Категорично заборонено використовувати <ul>, <ol>, <li>, <p>, <br>, <h1>-<h6> або Markdown (** чи *). Для списків використовуй звичайні емодзі або текстовий буліт '• ' на новому рядку.\n"
        "5. ОБОВ'ЯЗКОВО збережи без змін усі гіперпосилання формату <a href=\"...\">...</a> та всі URL-адреси, якщо вони є в оригінальному тексті.\n"
        "6. НЕ додавай жодних хештегів (вони прикріплюються системою автоматично).\n"
        "7. Відповідай ВИКЛЮЧНО готовим покращеним текстом публікації. Без жодних вступів на зразок 'Ось покращений варіант:' чи коментарів у кінці."
    )

    try:
        response = await client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": original_text}
            ],
            temperature=0.7,
            max_tokens=1000,
            timeout=25.0
        )
        improved = response.choices[0].message.content
        if improved:
            from bot.utils.message_utils import sanitize_telegram_html
            return sanitize_telegram_html(improved)
    except Exception as e:
        logger.error(f"Error improving news text with GPT: {e}")

    return None

