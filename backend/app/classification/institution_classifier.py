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
from backend.app.llm.prompts import INSTITUTION_CLASSIFIER_PROMPT, BATCH_INSTITUTION_CLASSIFIER_PROMPT

logger = logging.getLogger("InstitutionClassifier")

def normalize_institution_name(name: str) -> str:
    """Canonicalize institution names for consistent cache lookup (ignore punctuation/country suffix)."""
    s = (name or "").lower().strip()
    # Strip trailing ", india" or city/state parenthetical/trailing suffix when redundant
    s = re.sub(r",\s*india\s*$", "", s)
    s = re.sub(r"\([^)]*\)", " ", s)
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s

class InstitutionClassifier:
    def __init__(self, cache_file: Optional[Path] = None):
        self.cache_file = cache_file or (settings.CACHE_DIR / "institutions.json")
        self.cache = self._load_file_cache()
        self.provider = get_llm_provider()
        self.json_validator = JSONValidator()
        self.retry_handler = RetryHandler()

    def _lookup_memory_cache(self, name_clean: str) -> Optional[Dict[str, Any]]:
        raw_key = name_clean.lower()
        if raw_key in self.cache:
            return self.cache[raw_key]
        norm_key = normalize_institution_name(name_clean)
        if not norm_key:
            return None
        if norm_key in self.cache:
            return self.cache[norm_key]
        matches = [v for k, v in self.cache.items() if normalize_institution_name(k) == norm_key]
        if matches:
            return max(matches, key=lambda x: len(str(x.get("institution") or "")))
        return None

    def _load_file_cache(self) -> Dict[str, Any]:
        if self.cache_file.exists():
            try:
                with open(self.cache_file, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                logger.warning(f"Failed to read institution cache file: {e}")
        return {}

    def _save_file_cache(self):
        try:
            self.cache_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self.cache_file, "w", encoding="utf-8") as f:
                json.dump(self.cache, f, indent=2)
        except Exception as e:
            logger.warning(f"Failed to save institution cache file: {e}")

    def _get_db_cache(self, name: str) -> Optional[Dict[str, Any]]:
        conn = None
        try:
            conn = get_db_connection(settings.DB_PATH)
            cursor = conn.cursor()
            cursor.execute("SELECT institution_name, tier, score, reason FROM institution_cache WHERE LOWER(institution_name)=?", (name.lower(),))
            row = cursor.fetchone()
            if row:
                return {
                    "institution": row["institution_name"],
                    "tier": row["tier"],
                    "score": row["score"],
                    "reason": row["reason"]
                }
            norm_key = normalize_institution_name(name)
            if norm_key:
                cursor.execute("SELECT institution_name, tier, score, reason FROM institution_cache")
                matches = [r for r in cursor.fetchall() if normalize_institution_name(r["institution_name"]) == norm_key]
                if matches:
                    best = max(matches, key=lambda r: len(str(r["institution_name"] or "")))
                    return {
                        "institution": best["institution_name"],
                        "tier": best["tier"],
                        "score": best["score"],
                        "reason": best["reason"]
                    }
        except Exception as e:
            logger.warning(f"DB cache read error: {e}")
        finally:
            if conn:
                conn.close()
        return None

    def _save_db_cache(self, name: str, tier: str, score: float, reason: str):
        conn = None
        try:
            conn = get_db_connection(settings.DB_PATH)
            cursor = conn.cursor()
            cursor.execute("""
            INSERT OR REPLACE INTO institution_cache (institution_name, tier, score, reason, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """, (name, tier, score, reason, datetime.now().isoformat()))
            conn.commit()
        except Exception as e:
            logger.warning(f"DB cache save error: {e}")
        finally:
            if conn:
                conn.close()

    def classify(self, institution_name: Optional[str]) -> Dict[str, Any]:
        if not institution_name or not isinstance(institution_name, str) or not institution_name.strip():
            return {
                "institution": "Unknown",
                "tier": "Tier 3",
                "score": settings.TIER_3_SCORE,
                "reason": "Missing or invalid institution name"
            }

        name_clean = institution_name.strip()
        key = normalize_institution_name(name_clean) or name_clean.lower()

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
        prompt = INSTITUTION_CLASSIFIER_PROMPT.format(institution_name=name_clean)

        def _call_classifier() -> Dict[str, Any]:
            raw = self.provider.generate(prompt)
            data = self.json_validator.parse_json(raw)
            if isinstance(data, dict):
                tier = data.get("tier", "Tier 3")
                reason = data.get("reason", "LLM Tier Classification")
                score = settings.TIER_1_SCORE if tier == "Tier 1" else (settings.TIER_2_SCORE if tier == "Tier 2" else settings.TIER_3_SCORE)
                return {
                    "institution": name_clean,
                    "tier": tier,
                    "score": score,
                    "reason": reason
                }
            raise ValueError("LLM response is not a valid JSON object.")

        try:
            res = self.retry_handler.execute_with_retry(_call_classifier)
        except Exception as e:
            logger.warning(f"Institution classifier failed for '{name_clean}': {e}. Applying heuristic classification.")
            # Heuristic check for prominent Tier 1 and Tier 2 institutions / companies
            tier_1_patterns = [
                r"\b(iit|indian institute of technology)\b",
                r"\b(iisc|indian institute of science)\b",
                r"\b(nit|national institute of technology)\b",
                r"\b(bits pilani|birla institute of technology and science)\b",
                r"\b(iiit)\b",
                r"\b(stanford|harvard|mit|oxford|cambridge|berkeley|caltech|princeton|yale|columbia|cmu|carnegie mellon)\b",
                r"\b(google|microsoft|amazon|apple|meta|facebook|intel|nvidia|netflix|ibm|oracle|cisco|qualcomm|adobe|salesforce)\b",
                r"\b(tata consultancy|tcs|infosys|wipro|cognizant|accenture|deloitte|reliance|tata motors|larsen & toubro|l&t)\b",
                r"\b(isro|drdo|csir|barc|bhabha atomic|nasa)\b",
            ]
            tier_2_patterns = [
                r"\b(university|vishwavidyalaya|vidyapeeth|institute of technology|engineering college)\b",
                r"\b(technologies|solutions|infotech|software|pvt ltd|private limited|limited|corp|corporation|inc|llc)\b",
            ]
            
            matched_tier = "Tier 3"
            reason = "Heuristic classification: default Tier 3"
            for pat in tier_1_patterns:
                if re.search(pat, key):
                    matched_tier = "Tier 1"
                    reason = "Heuristic classification: recognized top-tier institution/organization"
                    break
            if matched_tier == "Tier 3":
                for pat in tier_2_patterns:
                    if re.search(pat, key):
                        matched_tier = "Tier 2"
                        reason = "Heuristic classification: recognized university/company"
                        break
            
            score = settings.TIER_1_SCORE if matched_tier == "Tier 1" else (settings.TIER_2_SCORE if matched_tier == "Tier 2" else settings.TIER_3_SCORE)
            res = {
                "institution": name_clean,
                "tier": matched_tier,
                "score": score,
                "reason": reason
            }

        # Save to caches
        self.cache[key] = res
        self._save_file_cache()
        self._save_db_cache(name_clean, res["tier"], res["score"], res["reason"])

        return res

    def classify_batch(self, institution_names: List[str]) -> Dict[str, Dict[str, Any]]:
        """
        Classify multiple educational institutions in a single request where possible.
        """
        results = {}
        uncached_by_norm: Dict[str, List[str]] = {}

        for inst in institution_names:
            if not inst or not isinstance(inst, str) or not inst.strip():
                results[inst] = {
                    "institution": "Unknown",
                    "tier": "Tier 3",
                    "score": settings.TIER_3_SCORE,
                    "reason": "Missing institution name"
                }
                continue

            i_clean = inst.strip()
            norm_key = normalize_institution_name(i_clean) or i_clean.lower()
            mem_res = self._lookup_memory_cache(i_clean)
            if mem_res:
                results[i_clean] = mem_res
            else:
                db_res = self._get_db_cache(i_clean)
                if db_res:
                    self.cache[norm_key] = db_res
                    results[i_clean] = db_res
                else:
                    uncached_by_norm.setdefault(norm_key, []).append(i_clean)

        if not uncached_by_norm:
            return results

        uncached = [variants[0] for variants in uncached_by_norm.values()]
        logger.info(f"Classifying {len(uncached)} institutions in batch...")
        prompt = BATCH_INSTITUTION_CLASSIFIER_PROMPT.format(institutions_json=json.dumps(uncached))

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
                inst_name = item.get("institution")
                if not inst_name:
                    continue
                tier = item.get("tier", "Tier 3")
                score = settings.TIER_1_SCORE if tier == "Tier 1" else (settings.TIER_2_SCORE if tier == "Tier 2" else settings.TIER_3_SCORE)
                reason = item.get("reason", "Batch LLM classification")

                res_obj = {
                    "institution": inst_name,
                    "tier": tier,
                    "score": score,
                    "reason": reason
                }
                norm_key = normalize_institution_name(inst_name) or inst_name.lower()
                self.cache[norm_key] = res_obj
                self._save_db_cache(inst_name, tier, score, reason)
                results[inst_name] = res_obj
                for variant in uncached_by_norm.get(norm_key, []):
                    results[variant] = res_obj
            self._save_file_cache()
        except Exception as e:
            logger.warning(f"Batch institution classification failed ({e}). Falling back to individual processing.")

        for norm_key, variants in uncached_by_norm.items():
            canonical = variants[0]
            if canonical not in results:
                res_obj = self.classify(canonical)
                results[canonical] = res_obj
            for variant in variants:
                results[variant] = results[canonical]

        return results
