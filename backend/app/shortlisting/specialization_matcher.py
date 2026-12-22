import json
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from backend.app.llm.base import LLMProvider
from backend.app.llm.extraction import get_llm_provider
from backend.app.llm.json_validator import JSONValidator
from backend.app.llm.retry_handler import RetryHandler

logger = logging.getLogger("SpecializationMatcher")

# Abbreviation expansions applied during normalization
_ABBREVIATIONS: Dict[str, str] = {
    "cs": "computer science",
    "cse": "computer science and engineering",
    "ece": "electronics and communication engineering",
    "eee": "electrical and electronics engineering",
    "ee": "electrical engineering",
    "it": "information technology",
    "ai": "artificial intelligence",
    "ml": "machine learning",
    "dl": "deep learning",
    "ds": "data science",
    "se": "software engineering",
    "ca": "computer applications",
    "mca": "computer applications",
    "me": "mechanical engineering",
    "ce": "civil engineering",
    "che": "chemical engineering",
    "engg": "engineering",
    "eng": "engineering",
    "sci": "science",
    "tech": "technology",
    "comm": "communication",
    "comms": "communication",
    "elec": "electrical",
    "info": "information",
    "comp": "computer",
    "app": "applications",
    "apps": "applications",
    "application": "applications",
    "mgmt": "management",
    "stats": "statistics",
    "math": "mathematics",
    "maths": "mathematics",
    "phys": "physics",
    "eco": "economics",
}

# Strict known-equivalent discipline groups (true synonyms/naming variants only —
# NEVER broader->narrower or merely related disciplines).
EQUIVALENT_DISCIPLINE_GROUPS: List[set] = [
    {"computer science", "computer science and engineering"},
    {"electronics and communication", "electronics and communication engineering", "electronics and communications", "electronics and communications engineering"},
    {"electrical and electronics", "electrical and electronics engineering"},
    {"electrical", "electrical engineering"},
    {"information technology", "information systems and technology"},
    {"software", "software engineering"},
    {"mechanical", "mechanical engineering"},
    {"civil", "civil engineering"},
    {"chemical", "chemical engineering"},
    {"computer applications"},
    {"artificial intelligence"},
    {"machine learning"},
    {"data science"},
]

VALID_CLASSIFICATIONS = {
    "exact_match",
    "equivalent_discipline",
    "relevant_subfield",
    "broader_field",
    "related_but_different",
    "unrelated",
    "uncertain",
}

ACCEPTED_CLASSIFICATIONS = {
    "exact_match",
    "equivalent_discipline",
    "relevant_subfield",
}

SPECIALIZATION_MATCHER_PROMPT = """You are an academic recruitment specialization verifier.
Determine whether the candidate's specialization matches ANY of the recruiter's required specializations (OR condition: matching even one required specialization is sufficient).

Recruiter Required Specializations (OR):
{required_json}

Candidate Profile Context:
{candidate_json}

Classify the SINGLE BEST relationship between the candidate's actual specialization/research area and the recruiter's required specializations into EXACTLY ONE of:
- "exact_match": Same specialization (ignoring wording/abbreviation differences).
- "equivalent_discipline": Standard equivalent academic discipline name (e.g., CSE vs Computer Science).
- "relevant_subfield": Candidate's specialization is a valid, direct subfield of a required specialization (e.g., Wireless Communication under Electronics and Communication Engineering, or Materials Science under Experimental Condensed Matter Physics when supported by evidence).
- "broader_field": Candidate only lists a generic parent field with NO clear evidence matching the specific required subfield (e.g., generic "Physics" with no experimental evidence for "Experimental Physics").
- "related_but_different": Nearby field with distinct methodology/focus (e.g., "Theoretical Physics" for "Experimental Physics", or "Structural Engineering" for "Electrical Engineering").
- "unrelated": Clearly different discipline.
- "uncertain": Insufficient or ambiguous evidence to decide reliably.

Guidelines:
- Use the candidate's degree specialization, thesis title, research interests, and publication titles (when provided) as evidence.
- Do NOT accept broader_field or related_but_different as a match.
- Do NOT invent missing qualifications or research areas.
- Pick the single strongest supported match across all required specializations (OR logic).

Return ONLY valid JSON with no markdown:
{{
  "classification": "exact_match | equivalent_discipline | relevant_subfield | broader_field | related_but_different | unrelated | uncertain",
  "matched_requirement": "The matching recruiter specialization or null",
  "candidate_evidence": "Brief quote/summary from candidate context supporting the decision",
  "reason": "Concise explanation of the decision"
}}
"""


def normalize_specialization(text: str) -> str:
    """Normalize capitalization, punctuation, symbols, and common academic abbreviations."""
    if not text or not isinstance(text, str):
        return ""
    s = text.lower().strip()
    # Replace symbols with words/spaces
    s = s.replace("&", " and ").replace("/", " ").replace("-", " ")
    # Collapse dotted acronyms like "I.T.", "C.S.E.", "E.C.E." -> "it", "cse", "ece"
    s = re.sub(r"\b(?:[a-z]\.){2,}[a-z]?(?!\w)", lambda m: m.group(0).replace(".", ""), s)
    # Remove remaining punctuation (keep letters, digits, whitespace)
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    if not s:
        return ""

    # Expand standalone abbreviations (expand once)
    tokens = s.split()
    expanded_tokens: List[str] = []
    for tok in tokens:
        expanded = _ABBREVIATIONS.get(tok)
        if expanded:
            expanded_tokens.extend(expanded.split())
        else:
            expanded_tokens.append(tok)

    # Collapse consecutive duplicates introduced by expansion and drop filler "in"/"of" at edges
    cleaned: List[str] = []
    for tok in expanded_tokens:
        if cleaned and tok == cleaned[-1]:
            continue
        cleaned.append(tok)

    return " ".join(cleaned).strip()


def split_required_specializations(required_spec: str) -> List[str]:
    """Split recruiter specialization string into individual OR-condition options."""
    if not required_spec or not isinstance(required_spec, str):
        return []
    return [part.strip() for part in re.split(r"[,;|]+", required_spec) if part.strip()]


def _are_known_equivalents(norm_req: str, norm_stream: str) -> bool:
    if not norm_req or not norm_stream:
        return False
    if norm_req == norm_stream:
        return True
    for group in EQUIVALENT_DISCIPLINE_GROUPS:
        if norm_req in group and norm_stream in group:
            return True
    return False


def _build_candidate_payload(
    candidate_streams: List[str],
    candidate_context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Build compact JSON-serializable candidate evidence payload using only already-extracted data."""
    payload: Dict[str, Any] = {
        "degree_specializations": [s.strip() for s in candidate_streams if isinstance(s, str) and s.strip()]
    }
    if not candidate_context or not isinstance(candidate_context, dict):
        return payload

    if candidate_context.get("education_degrees"):
        payload["education_degrees"] = candidate_context["education_degrees"]
    if candidate_context.get("thesis_title"):
        payload["thesis_title"] = candidate_context["thesis_title"]
    if candidate_context.get("research_interests"):
        payload["research_interests"] = candidate_context["research_interests"]
    if candidate_context.get("publication_titles"):
        payload["publication_titles"] = candidate_context["publication_titles"][:10]
    return payload


def _has_any_research_context(candidate_payload: Dict[str, Any]) -> bool:
    return bool(
        candidate_payload.get("thesis_title")
        or candidate_payload.get("research_interests")
        or candidate_payload.get("publication_titles")
    )


def _format_decision_reason(
    classification: str,
    matched_req: Optional[str],
    raw_reason: str,
    evidence: str,
    required_spec: str,
    method: str,
) -> str:
    ev_suffix = f" [Evidence: {evidence}]" if evidence else ""
    req_suffix = f" (matched '{matched_req}' from '{required_spec}')" if matched_req else f" (required: '{required_spec}')"

    if classification == "exact_match":
        return f"Specialization exact match{req_suffix}: {raw_reason}{ev_suffix}"
    if classification == "equivalent_discipline":
        return f"Specialization equivalent discipline ({method}){req_suffix}: {raw_reason}{ev_suffix}"
    if classification == "relevant_subfield":
        return f"Specialization relevant subfield ({method}){req_suffix}: {raw_reason}{ev_suffix}"
    if classification == "broader_field":
        return f"Specialization NOT accepted (broader field){req_suffix}: {raw_reason}{ev_suffix}"
    if classification == "related_but_different":
        return f"Specialization NOT accepted (related but different){req_suffix}: {raw_reason}{ev_suffix}"
    if classification == "unrelated":
        return f"Specialization NOT matched (unrelated){req_suffix}: {raw_reason}{ev_suffix}"
    return f"[HUMAN REVIEW REQUIRED] Specialization uncertain{req_suffix}: {raw_reason}{ev_suffix}"


def _call_llm_specialization_verifier(
    req_list: List[str],
    candidate_payload: Dict[str, Any],
    provider: Optional[LLMProvider] = None,
) -> Dict[str, Any]:
    """Send all candidate context and recruiter specializations together in a single LLM call."""
    llm = provider if provider is not None else get_llm_provider()
    prompt = SPECIALIZATION_MATCHER_PROMPT.format(
        required_json=json.dumps(req_list, ensure_ascii=False),
        candidate_json=json.dumps(candidate_payload, ensure_ascii=False, indent=2),
    )
    validator = JSONValidator()
    retry_handler = RetryHandler(max_retries=2, delay=0.5)

    def _invoke() -> Dict[str, Any]:
        raw = llm.generate(prompt)
        data = validator.parse_json(raw)
        if not isinstance(data, dict):
            raise ValueError("LLM specialization response is not a JSON object.")
        classification = str(data.get("classification") or "").strip().lower()
        if classification not in VALID_CLASSIFICATIONS:
            raise ValueError(f"Invalid specialization classification label: {classification!r}")
        return {
            "classification": classification,
            "matched_requirement": data.get("matched_requirement"),
            "candidate_evidence": str(data.get("candidate_evidence") or "").strip(),
            "reason": str(data.get("reason") or "").strip() or f"LLM classified as {classification}",
        }

    return retry_handler.execute_with_retry(_invoke)


def evaluate_specialization_match(
    required_spec: str,
    candidate_streams: List[str],
    candidate_context: Optional[Dict[str, Any]] = None,
    provider: Optional[LLMProvider] = None,
    use_llm: bool = True,
) -> Dict[str, Any]:
    """
    Hybrid specialization matcher:
      1. Normalize and split recruiter specializations (OR logic).
      2. Deterministic exact match and known-equivalent discipline match first (no LLM call).
      3. Single semantic LLM verification call with candidate context when no deterministic match exists.
      4. Deterministic policy enforcement: accept only exact_match, equivalent_discipline, relevant_subfield;
         flag uncertain or failed LLM checks for human review.
    No caching is performed here.
    """
    if not required_spec or not required_spec.strip() or required_spec.strip().lower() == "any":
        return {
            "matched": True,
            "classification": "exact_match",
            "matched_requirement": None,
            "candidate_evidence": "",
            "human_review_required": False,
            "method": "deterministic",
            "reason": "No specialization requirement",
        }

    req_list = split_required_specializations(required_spec)
    if not req_list:
        return {
            "matched": True,
            "classification": "exact_match",
            "matched_requirement": None,
            "candidate_evidence": "",
            "human_review_required": False,
            "method": "deterministic",
            "reason": "No specialization requirement",
        }

    clean_streams = [s.strip() for s in (candidate_streams or []) if isinstance(s, str) and s.strip()]
    norm_reqs = [(req, normalize_specialization(req)) for req in req_list]
    norm_streams = [(st, normalize_specialization(st)) for st in clean_streams]

    # Stage 1: Deterministic exact normalized match
    for raw_stream, n_stream in norm_streams:
        if not n_stream:
            continue
        for raw_req, n_req in norm_reqs:
            if n_req and n_stream == n_req:
                return {
                    "matched": True,
                    "classification": "exact_match",
                    "matched_requirement": raw_req,
                    "candidate_evidence": raw_stream,
                    "human_review_required": False,
                    "method": "deterministic",
                    "reason": _format_decision_reason(
                        "exact_match", raw_req,
                        f"'{raw_stream}' matches '{raw_req}'",
                        "", required_spec, "deterministic",
                    ),
                }

    # Stage 2: Deterministic known-equivalent discipline match
    for raw_stream, n_stream in norm_streams:
        if not n_stream:
            continue
        for raw_req, n_req in norm_reqs:
            if _are_known_equivalents(n_req, n_stream):
                return {
                    "matched": True,
                    "classification": "equivalent_discipline",
                    "matched_requirement": raw_req,
                    "candidate_evidence": raw_stream,
                    "human_review_required": False,
                    "method": "deterministic",
                    "reason": _format_decision_reason(
                        "equivalent_discipline", raw_req,
                        f"'{raw_stream}' is a known equivalent of '{raw_req}'",
                        "", required_spec, "deterministic",
                    ),
                }

    candidate_payload = _build_candidate_payload(clean_streams, candidate_context)

    # No candidate specialization AND no research/thesis evidence at all -> flag for human review
    if not clean_streams and not _has_any_research_context(candidate_payload):
        return {
            "matched": False,
            "classification": "uncertain",
            "matched_requirement": None,
            "candidate_evidence": "",
            "human_review_required": True,
            "method": "deterministic",
            "reason": f"[HUMAN REVIEW REQUIRED] No specialization or research information available to verify against '{required_spec}'.",
        }

    # Stage 3: Single semantic LLM call fallback
    if not use_llm:
        return {
            "matched": False,
            "classification": "uncertain",
            "matched_requirement": None,
            "candidate_evidence": ", ".join(clean_streams),
            "human_review_required": True,
            "method": "deterministic_only",
            "reason": f"[HUMAN REVIEW REQUIRED] No deterministic match for '{required_spec}' in candidate streams: {', '.join(clean_streams) or 'None'} (LLM verification disabled).",
        }

    try:
        llm_res = _call_llm_specialization_verifier(req_list, candidate_payload, provider=provider)
    except Exception as exc:
        logger.warning(f"LLM specialization verification failed for '{required_spec}': {exc}")
        return {
            "matched": False,
            "classification": "uncertain",
            "matched_requirement": None,
            "candidate_evidence": ", ".join(clean_streams),
            "human_review_required": True,
            "method": "llm_error",
            "reason": (
                f"[HUMAN REVIEW REQUIRED] Semantic specialization verification failed ({exc}). "
                f"Candidate streams: {', '.join(clean_streams) or 'None'} vs required '{required_spec}'."
            ),
        }

    classification = llm_res["classification"]
    matched = classification in ACCEPTED_CLASSIFICATIONS
    human_review = classification == "uncertain"
    matched_req = llm_res.get("matched_requirement") if matched else None
    evidence = llm_res.get("candidate_evidence") or ""
    reason = _format_decision_reason(
        classification, matched_req, llm_res["reason"], evidence, required_spec, "llm"
    )

    return {
        "matched": matched,
        "classification": classification,
        "matched_requirement": matched_req,
        "candidate_evidence": evidence,
        "human_review_required": human_review,
        "method": "llm",
        "reason": reason,
    }


def matches_specialization(
    required_spec: str,
    candidate_streams: List[str],
    candidate_context: Optional[Dict[str, Any]] = None,
    provider: Optional[LLMProvider] = None,
    use_llm: bool = True,
) -> Tuple[bool, str]:
    """Backward-compatible tuple interface returning (matched, reason)."""
    decision = evaluate_specialization_match(
        required_spec=required_spec,
        candidate_streams=candidate_streams,
        candidate_context=candidate_context,
        provider=provider,
        use_llm=use_llm,
    )
    return decision["matched"], decision["reason"]
