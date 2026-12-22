import json
import re
import logging
from pathlib import Path
from typing import Dict, Any, Optional, List
from datetime import datetime

from backend.app.config import settings
from backend.app.models.database import get_db_connection
from backend.app.llm.extraction import get_llm_provider
from backend.app.llm.json_validator import JSONValidator
from backend.app.llm.retry_handler import RetryHandler
from backend.app.llm.prompts import PUBLICATION_CLASSIFIER_PROMPT, BATCH_PUBLICATION_CLASSIFIER_PROMPT

logger = logging.getLogger("PublicationClassifier")

_VENUE_ABBREVS = {
    "j": "journal",
    "int": "international",
    "intl": "international",
    "eur": "european",
    "phys": "phys",
    "physics": "phys",
    "physical": "phys",
    "appl": "applied",
    "proc": "proceedings",
    "proceeding": "proceedings",
    "symp": "symposium",
    "syymp": "symposium",
    "symposiums": "symposium",
    "conf": "conference",
    "mater": "materials",
    "sci": "science",
    "rev": "review",
    "adv": "advances",
    "technol": "technology",
    "electron": "electronics",
    "condens": "condensed",
    "ser": "series",
    "eng": "engineering",
    "mech": "mechanical",
    "compd": "compounds",
    "cryst": "crystal",
    "thermophys": "thermophysics",
    "surf": "surfaces",
    "stat": "statistical",
    "res": "research",
    "soc": "society",
    "trans": "transactions",
    "lett": "letters",
    "dept": "department",
}

_VENUE_STOPWORDS = {"the", "of", "in", "and", "for", "on", "a", "an"}

def normalize_venue_name(venue_name: str) -> str:
    """Canonicalize publication venue names for consistent cache lookup across candidates."""
    s = (venue_name or "").lower().strip()
    # Strip trailing bibliographic noise (vol/no/pp/doi/page/urls/years)
    s = re.sub(r"https?://\S+", " ", s)
    s = re.sub(r"\bdoi\s*:\s*\S+", " ", s)
    s = re.sub(r"\b(vol|no|pp|page)\.?\s*\d[\w\-]*", " ", s)
    s = re.sub(r"\b(19|20)\d{2}\b", " ", s)
    # Strip leading ordinal edition numbers (e.g. '5th ', '66th ', 'xxiv ')
    s = re.sub(r"^\s*(\d+(?:st|nd|rd|th)|[ivxlcdm]+)\s+", " ", s)
    # Remove punctuation
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    tokens = []
    for tok in s.split():
        if tok in _VENUE_STOPWORDS:
            continue
        tokens.append(_VENUE_ABBREVS.get(tok, tok))
    return " ".join(tokens).strip()

class PublicationClassifier:
    def __init__(self, cache_file: Optional[Path] = None):
        self.cache_file = cache_file or (settings.CACHE_DIR / "publication_venues.json")
        self.cache = self._load_file_cache()
        self.provider = get_llm_provider()
        self.json_validator = JSONValidator()
        self.retry_handler = RetryHandler()

    def _lookup_memory_cache(self, name_clean: str) -> Optional[Dict[str, Any]]:
        raw_key = name_clean.lower()
        if raw_key in self.cache:
            return self.cache[raw_key]
        norm_key = normalize_venue_name(name_clean)
        if not norm_key:
            return None
        if norm_key in self.cache:
            return self.cache[norm_key]
        # Scan existing cache entries (without modifying the cache file) for normalized match
        matches = [v for k, v in self.cache.items() if normalize_venue_name(k) == norm_key]
        if matches:
            # Prefer canonical longest venue_name entry deterministically
            best = max(matches, key=lambda x: len(str(x.get("venue_name") or "")))
            return best
        return None

    def _load_file_cache(self) -> Dict[str, Any]:
        if self.cache_file.exists():
            try:
                with open(self.cache_file, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                logger.warning(f"Failed to read publication venue cache file: {e}")
        return {}

    def _save_file_cache(self):
        try:
            self.cache_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self.cache_file, "w", encoding="utf-8") as f:
                json.dump(self.cache, f, indent=2)
        except Exception as e:
            logger.warning(f"Failed to save publication venue cache file: {e}")

    def _get_db_cache(self, venue: str) -> Optional[Dict[str, Any]]:
        conn = None
        try:
            conn = get_db_connection(settings.DB_PATH)
            cursor = conn.cursor()
            cursor.execute("SELECT venue_name, tier, score, reason FROM publication_venue_cache WHERE LOWER(venue_name)=?", (venue.lower(),))
            row = cursor.fetchone()
            if row:
                return {
                    "venue_name": row["venue_name"],
                    "tier": row["tier"],
                    "score": row["score"],
                    "reason": row["reason"]
                }
            norm_key = normalize_venue_name(venue)
            if norm_key:
                cursor.execute("SELECT venue_name, tier, score, reason FROM publication_venue_cache")
                matches = [r for r in cursor.fetchall() if normalize_venue_name(r["venue_name"]) == norm_key]
                if matches:
                    best = max(matches, key=lambda r: len(str(r["venue_name"] or "")))
                    return {
                        "venue_name": best["venue_name"],
                        "tier": best["tier"],
                        "score": best["score"],
                        "reason": best["reason"]
                    }
        except Exception as e:
            logger.warning(f"DB venue cache read error: {e}")
        finally:
            if conn:
                conn.close()
        return None

    def _save_db_cache(self, venue: str, tier: str, score: float, reason: str):
        conn = None
        try:
            conn = get_db_connection(settings.DB_PATH)
            cursor = conn.cursor()
            cursor.execute("""
            INSERT OR REPLACE INTO publication_venue_cache (venue_name, tier, score, reason, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """, (venue, tier, score, reason, datetime.now().isoformat()))
            conn.commit()
        except Exception as e:
            logger.warning(f"DB venue cache save error: {e}")
        finally:
            if conn:
                conn.close()

    def classify(self, venue_name: Optional[str]) -> Dict[str, Any]:
        if not venue_name or not isinstance(venue_name, str) or not venue_name.strip():
            return {
                "venue_name": "Unknown",
                "tier": "Tier 3",
                "score": settings.TIER_3_SCORE,
                "reason": "Missing or invalid venue name"
            }

        name_clean = venue_name.strip()
        key = normalize_venue_name(name_clean) or name_clean.lower()

        # 1. Check in-memory file cache (exact + normalized)
        mem_res = self._lookup_memory_cache(name_clean)
        if mem_res:
            return mem_res

        # 2. Check DB cache (exact + normalized)
        db_res = self._get_db_cache(name_clean)
        if db_res:
            self.cache[key] = db_res
            return db_res

        # 3. Perform LLM classification with JSON validation & retries
        prompt = PUBLICATION_CLASSIFIER_PROMPT.format(venue_name=name_clean)

        def _call_classifier() -> Dict[str, Any]:
            raw = self.provider.generate(prompt)
            data = self.json_validator.parse_json(raw)
            if isinstance(data, dict):
                tier = data.get("tier", "Tier 3")
                reason = data.get("reason", "LLM Venue Tiering")
                score = settings.TIER_1_SCORE if tier == "Tier 1" else (settings.TIER_2_SCORE if tier == "Tier 2" else settings.TIER_3_SCORE)
                return {
                    "venue_name": name_clean,
                    "tier": tier,
                    "score": score,
                    "reason": reason
                }
            raise ValueError("LLM response is not a valid JSON object.")

        try:
            res = self.retry_handler.execute_with_retry(_call_classifier)
        except Exception as e:
            logger.warning(f"Publication classifier failed for '{name_clean}': {e}. Defaulting safely to Tier 3.")
            res = {
                "venue_name": name_clean,
                "tier": "Tier 3",
                "score": settings.TIER_3_SCORE,
                "reason": "Defaulted due to classification parsing error"
            }

        # Save to caches under normalized key so variants hit the same entry
        self.cache[key] = res
        self._save_file_cache()
        self._save_db_cache(name_clean, res["tier"], res["score"], res["reason"])

        return res

    def classify_batch(self, venue_names: List[str]) -> Dict[str, Dict[str, Any]]:
        """
        Classify multiple publication venues in a single request where possible.
        """
        results = {}
        uncached_by_norm: Dict[str, List[str]] = {}

        # Check caches first (exact + normalized) and deduplicate uncached variants
        for venue in venue_names:
            if not venue or not isinstance(venue, str) or not venue.strip():
                results[venue] = {
                    "venue_name": "Unknown",
                    "tier": "Tier 3",
                    "score": settings.TIER_3_SCORE,
                    "reason": "Missing venue name"
                }
                continue

            v_clean = venue.strip()
            norm_key = normalize_venue_name(v_clean) or v_clean.lower()
            mem_res = self._lookup_memory_cache(v_clean)
            if mem_res:
                results[v_clean] = mem_res
            else:
                db_res = self._get_db_cache(v_clean)
                if db_res:
                    self.cache[norm_key] = db_res
                    results[v_clean] = db_res
                else:
                    uncached_by_norm.setdefault(norm_key, []).append(v_clean)

        if not uncached_by_norm:
            return results

        # Send one canonical representative per normalized venue key
        uncached = [variants[0] for variants in uncached_by_norm.values()]
        logger.info(f"Classifying {len(uncached)} publication venues in batch...")
        prompt = BATCH_PUBLICATION_CLASSIFIER_PROMPT.format(venues_json=json.dumps(uncached))

        def _call_batch() -> List[Dict[str, Any]]:
            raw = self.provider.generate(prompt)
            data = self.json_validator.parse_json(raw)
            if isinstance(data, dict) and "classifications" in data:
                return data["classifications"]
            elif isinstance(data, list):
                return data
            raise ValueError("Batch classification format mismatch.")

        try:
            batch_res = self.retry_handler.execute_with_retry(_call_batch)
            for item in batch_res:
                v_name = item.get("venue_name")
                if not v_name:
                    continue
                tier = item.get("tier", "Tier 3")
                score = settings.TIER_1_SCORE if tier == "Tier 1" else (settings.TIER_2_SCORE if tier == "Tier 2" else settings.TIER_3_SCORE)
                reason = item.get("reason", "Batch LLM classification")

                res_obj = {
                    "venue_name": v_name,
                    "tier": tier,
                    "score": score,
                    "reason": reason
                }
                norm_key = normalize_venue_name(v_name) or v_name.lower()
                self.cache[norm_key] = res_obj
                self._save_db_cache(v_name, tier, score, reason)
                results[v_name] = res_obj
                for variant in uncached_by_norm.get(norm_key, []):
                    results[variant] = res_obj
            self._save_file_cache()
        except Exception as e:
            logger.warning(f"Batch venue classification failed ({e}). Falling back to individual venue processing.")

        # Fallback for any uncached venues not resolved by batch
        for norm_key, variants in uncached_by_norm.items():
            canonical = variants[0]
            if canonical not in results:
                res_obj = self.classify(canonical)
                results[canonical] = res_obj
            for variant in variants:
                results[variant] = results[canonical]

        return results
