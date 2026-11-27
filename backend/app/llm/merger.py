import json
import logging
from typing import Dict, Any, List, Optional
from backend.app.llm.base import LLMProvider
from backend.app.llm.json_validator import JSONValidator
from backend.app.llm.prompts import MERGE_SYSTEM_PROMPT, MERGE_USER_PROMPT_TEMPLATE, SCHEMA_STR_TEMPLATE

logger = logging.getLogger("HierarchicalMerger")

class HierarchicalMerger:
    """
    Hierarchical (pairwise binary) LLM-only merger for combining partial resume JSON outputs.
    """
    def __init__(self, provider: LLMProvider):
        self.provider = provider
        self.json_validator = JSONValidator()

    def merge_two(self, json_a: Dict[str, Any], json_b: Dict[str, Any]) -> Dict[str, Any]:
        """
        Merge two partial candidate JSON objects using only the LLM merge prompt.
        """
        if not json_a:
            return json_b or {}
        if not json_b:
            return json_a or {}

        prompt = MERGE_USER_PROMPT_TEMPLATE.replace("{schema_str}", SCHEMA_STR_TEMPLATE)\
                                           .replace("{json_a}", json.dumps(json_a, indent=2))\
                                           .replace("{json_b}", json.dumps(json_b, indent=2))
        system = MERGE_SYSTEM_PROMPT

        raw_response = None
        last_error: Optional[Exception] = None
        try:
            raw_response = self.provider.generate(prompt, system=system)
            merged_json = self.json_validator.parse_json(raw_response)
            if isinstance(merged_json, dict) and merged_json:
                return merged_json
            last_error = ValueError("LLM merge returned an empty or non-dict JSON response.")
        except Exception as e:
            last_error = e
            logger.warning(f"LLM merge pairwise execution failed: {e}.")
            if raw_response is not None:
                try:
                    # Attempt repair with LLM only if we got a response
                    repaired = self.json_validator.repair_with_llm(raw_response, self.provider)
                    if isinstance(repaired, dict) and repaired:
                        return repaired
                    last_error = ValueError("LLM merge repair returned an empty or non-dict JSON response.")
                except Exception as rep_err:
                    last_error = rep_err
                    logger.warning(f"LLM merge repair failed: {rep_err}.")

        raise RuntimeError(f"LLM-only pairwise merge failed: {last_error}")

    def merge_all(self, json_list: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Hierarchically (pairwise) merge a list of partial JSON objects using LLM only.
        """
        if not json_list:
            return {}
        if len(json_list) == 1:
            return json_list[0]

        print(f"[HIERARCHICAL-MERGE] Starting hierarchical merge of {len(json_list)} partial chunk outputs...", flush=True)
        logger.info(f"Hierarchically merging {len(json_list)} partial JSON objects...")
        current_level = json_list
        round_num = 0

        while len(current_level) > 1:
            round_num += 1
            next_level = []
            for i in range(0, len(current_level), 2):
                if i + 1 < len(current_level):
                    logger.debug(f"Merging pair at index {i} and {i+1}")
                    merged = self.merge_two(current_level[i], current_level[i+1])
                    next_level.append(merged)
                else:
                    # Odd element, carry forward to next round
                    next_level.append(current_level[i])
            print(f"[HIERARCHICAL-MERGE] Level {round_num}: Merged {len(current_level)} inputs -> {len(next_level)} intermediate outputs", flush=True)
            current_level = next_level

        final_result = current_level[0]
        print(f"[HIERARCHICAL-MERGE] ✓ Completed merge: Unified into consolidated candidate JSON.", flush=True)
        return final_result
