import json
from typing import Optional
import pytest

from backend.app.llm.base import LLMProvider
from backend.app.shortlisting.specialization_matcher import (
    evaluate_specialization_match,
    matches_specialization,
    normalize_specialization,
    split_required_specializations,
)
from backend.app.shortlisting.eligibility import evaluate_candidate_eligibility


class SpyLLMProvider(LLMProvider):
    """Fake LLM provider that records calls and returns a configurable response."""

    def __init__(self, response: str = "", should_raise: Optional[Exception] = None):
        self.response = response
        self.should_raise = should_raise
        self.calls = []

    def generate(self, prompt: str, system: Optional[str] = None) -> str:
        self.calls.append(prompt)
        if self.should_raise is not None:
            raise self.should_raise
        return self.response


# ---------------------------------------------------------------------------
# 1. Normalization & OR splitting
# ---------------------------------------------------------------------------

def test_normalize_specialization_handles_case_abbrev_and_punctuation():
    assert normalize_specialization("  CSE  ") == "computer science and engineering"
    assert normalize_specialization("Electronics & Comm. Engg.") == "electronics and communication engineering"
    assert normalize_specialization("ECE") == "electronics and communication engineering"
    assert normalize_specialization("AI / ML") == "artificial intelligence machine learning"
    assert normalize_specialization("I.T.") == "information technology"
    assert normalize_specialization("Comp. Sci. & Engg.") == "computer science and engineering"


def test_split_required_specializations_or_delimiters():
    assert split_required_specializations("Experimental Physics, Materials Science; Optics | Photonics") == [
        "Experimental Physics",
        "Materials Science",
        "Optics",
        "Photonics",
    ]


# ---------------------------------------------------------------------------
# 2. LLM-only semantic matching (always invokes LLM when requirement & evidence exist)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("required,candidate_streams", [
    ("Computer Science", ["CSE"]),
    ("Computer Science and Engineering", ["CS"]),
    ("Electronics and Communication Engineering", ["Electronics & Comm. Engg."]),
    ("Experimental Physics", ["experimental physics"]),
])
def test_specialization_always_uses_llm_semantic_stage(required, candidate_streams):
    spy = SpyLLMProvider(response=json.dumps({
        "classification": "equivalent_discipline",
        "matched_requirement": required,
        "candidate_evidence": candidate_streams[0],
        "reason": "Semantic LLM match.",
    }))
    decision = evaluate_specialization_match(required, candidate_streams, provider=spy)
    assert decision["matched"] is True
    assert decision["method"] == "llm"
    assert decision["human_review_required"] is False
    assert len(spy.calls) == 1


def test_any_or_empty_requirement_skips_llm():
    spy = SpyLLMProvider()
    matched, reason = matches_specialization("any", [], provider=spy)
    assert matched is True
    assert len(spy.calls) == 0


# ---------------------------------------------------------------------------
# 3. False-negative prevention via single semantic LLM call
# ---------------------------------------------------------------------------

def test_wireless_communication_matches_ece_as_relevant_subfield():
    spy = SpyLLMProvider(response=json.dumps({
        "classification": "relevant_subfield",
        "matched_requirement": "Electronics and Communication Engineering",
        "candidate_evidence": "PhD in Wireless Communication",
        "reason": "Wireless Communication is a direct core subfield of Electronics and Communication Engineering.",
    }))
    decision = evaluate_specialization_match(
        "Electrical Engineering, Electronics and Communication Engineering",
        ["Wireless Communication"],
        candidate_context={
            "thesis_title": "Massive MIMO Channel Estimation for 6G Networks",
            "research_interests": "Wireless systems, RF signal processing",
            "publication_titles": ["Beamforming for Millimeter-Wave Communication"],
        },
        provider=spy,
    )
    assert decision["matched"] is True
    assert decision["classification"] == "relevant_subfield"
    assert decision["human_review_required"] is False
    assert decision["method"] == "llm"
    assert decision["matched_requirement"] == "Electronics and Communication Engineering"
    # Single LLM call contains all required options and candidate context
    assert len(spy.calls) == 1
    sent_prompt = spy.calls[0]
    assert "Electrical Engineering" in sent_prompt
    assert "Electronics and Communication Engineering" in sent_prompt
    assert "Massive MIMO Channel Estimation for 6G Networks" in sent_prompt
    assert "Beamforming for Millimeter-Wave Communication" in sent_prompt


# ---------------------------------------------------------------------------
# 4. False-positive prevention (reject broader_field, related_but_different, unrelated)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("classification,expected_phrase", [
    ("related_but_different", "related but different"),
    ("broader_field", "broader field"),
    ("unrelated", "unrelated"),
])
def test_non_matching_llm_classifications_are_rejected(classification, expected_phrase):
    spy = SpyLLMProvider(response=json.dumps({
        "classification": classification,
        "matched_requirement": "Experimental Physics",
        "candidate_evidence": "Degree specialization",
        "reason": "Does not meet the specific experimental requirement.",
    }))
    decision = evaluate_specialization_match(
        "Experimental Physics",
        ["Theoretical Physics" if classification == "related_but_different" else "Physics"],
        provider=spy,
    )
    assert decision["matched"] is False
    assert decision["classification"] == classification
    assert decision["human_review_required"] is False
    assert expected_phrase in decision["reason"].lower()
    assert len(spy.calls) == 1


# ---------------------------------------------------------------------------
# 5. Uncertain & failed LLM calls flagged for human review
# ---------------------------------------------------------------------------

def test_uncertain_classification_flagged_for_human_review():
    spy = SpyLLMProvider(response=json.dumps({
        "classification": "uncertain",
        "matched_requirement": None,
        "candidate_evidence": "Interdisciplinary Applied Science",
        "reason": "Profile lacks enough detail to confirm subfield alignment.",
    }))
    decision = evaluate_specialization_match(
        "Experimental Physics",
        ["Applied Science"],
        provider=spy,
    )
    assert decision["matched"] is False
    assert decision["classification"] == "uncertain"
    assert decision["human_review_required"] is True
    assert "[HUMAN REVIEW REQUIRED]" in decision["reason"]


def test_llm_error_flagged_for_human_review():
    spy = SpyLLMProvider(should_raise=RuntimeError("Ollama unreachable"))
    decision = evaluate_specialization_match(
        "Experimental Physics",
        ["Theoretical Physics"],
        provider=spy,
    )
    assert decision["matched"] is False
    assert decision["classification"] == "uncertain"
    assert decision["human_review_required"] is True
    assert decision["method"] == "llm_error"
    assert "[HUMAN REVIEW REQUIRED]" in decision["reason"]


def test_malformed_llm_json_flagged_for_human_review():
    spy = SpyLLMProvider(response="not valid json at all")
    decision = evaluate_specialization_match(
        "Experimental Physics",
        ["Condensed Matter"],
        provider=spy,
    )
    assert decision["matched"] is False
    assert decision["human_review_required"] is True
    assert "[HUMAN REVIEW REQUIRED]" in decision["reason"]


def test_invalid_classification_label_flagged_for_human_review():
    spy = SpyLLMProvider(response='{"classification":"maybe_match","reason":"guess"}')
    decision = evaluate_specialization_match(
        "Experimental Physics",
        ["Physics"],
        provider=spy,
    )
    assert decision["matched"] is False
    assert decision["human_review_required"] is True
    assert "[HUMAN REVIEW REQUIRED]" in decision["reason"]


def test_no_candidate_streams_or_context_flags_human_review_without_llm():
    spy = SpyLLMProvider()
    decision = evaluate_specialization_match("Experimental Physics", [], provider=spy)
    assert decision["matched"] is False
    assert decision["human_review_required"] is True
    assert "[HUMAN REVIEW REQUIRED]" in decision["reason"]
    assert len(spy.calls) == 0


# ---------------------------------------------------------------------------
# 6. No caching mechanism
# ---------------------------------------------------------------------------

def test_no_specialization_cache_reuses_llm_on_repeat_calls():
    spy = SpyLLMProvider(response=json.dumps({
        "classification": "unrelated",
        "matched_requirement": None,
        "candidate_evidence": "Civil Engineering",
        "reason": "Unrelated discipline.",
    }))
    evaluate_specialization_match("Electrical Engineering", ["Civil Engineering"], provider=spy)
    evaluate_specialization_match("Electrical Engineering", ["Civil Engineering"], provider=spy)
    assert len(spy.calls) == 2


# ---------------------------------------------------------------------------
# 7. Eligibility integration passes already-extracted context cleanly
# ---------------------------------------------------------------------------

def test_eligibility_passes_profile_context_to_matcher(monkeypatch):
    captured = {}

    def _fake_matcher(required_spec, candidate_streams, candidate_context=None, **kwargs):
        captured["required_spec"] = required_spec
        captured["streams"] = candidate_streams
        captured["context"] = candidate_context
        return True, "Specialization relevant subfield (llm): verified"

    monkeypatch.setattr("backend.app.shortlisting.eligibility.matches_specialization", _fake_matcher)

    candidate = {
        "education": [
            {"qualification_type": "PhD", "degree": "Ph.D.", "stream": "Communication and Signal Processing", "thesis_title": "OFDM Systems"},
            {"qualification_type": "PG", "degree": "M.Tech", "stream": "Electronics"},
        ],
        "research_interests": "Wireless Communication, 6G",
        "publications": [{"publication_name": "MIMO Beamforming", "publication_year": 2024}],
        "experience": {"professional": [{"role": "Assistant Professor", "duration_years": 3.0}]},
        "total_experience": 3.0,
    }
    eligible, reasons, _, _ = evaluate_candidate_eligibility(
        candidate,
        required_degree="PhD",
        required_specialization="Electronics and Communication Engineering",
        minimum_experience=1.0,
        minimum_publications=1,
        publication_window_years=5,
    )
    assert eligible is True
    assert captured["streams"] == ["Communication and Signal Processing"]
    assert captured["context"]["thesis_title"] == "OFDM Systems"
    assert captured["context"]["research_interests"] == "Wireless Communication, 6G"
    assert captured["context"]["publication_titles"] == ["MIMO Beamforming"]
