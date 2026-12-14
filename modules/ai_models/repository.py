"""
Google GenAI SDK Repository for stateful Gemini chat sessions, multimedia context,
token usage tracking, and BigQuery metrics logging.
"""

import mimetypes
import os
import time
from typing import Any, Dict, List, Optional

import pandas as pd
from google import genai
from google.genai import types
from google.genai.errors import APIError

from modules.config import (
    GCP_PROJECT_ID,
    GEMINI_LOCATION,
    GEMINI_MODEL,
    PROJECT_ROOT,
    get_gemini_model_pricing,
)

DEFAULT_INSTRUCTION_FILE = os.path.join(PROJECT_ROOT, "instructions", "system_instruction.txt")
DEFAULT_UPDATE_INSTRUCTION_FILE = os.path.join(
    PROJECT_ROOT, "instructions", "update_task_instruction.txt"
)


def load_system_instruction(instruction_path: Optional[str] = None) -> str:
    """Loads system instruction text from file, falling back to default system_instruction.txt."""
    path = instruction_path or DEFAULT_INSTRUCTION_FILE
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return f.read().strip()
        except Exception as e:
            print(f"⚠️ Error reading instruction file '{path}': {e}")
    else:
        print(f"⚠️ Instruction file not found at '{path}'.")
    return ""


class GeminiStoryRepository:
    """Wrapper around Google GenAI SDK for generating and updating ClickUp stories."""

    def __init__(
        self,
        project_id: Optional[str] = GCP_PROJECT_ID,
        location_id: Optional[str] = None,
        model: Optional[str] = None,
        instruction_path: Optional[str] = None,
    ):
        self.project_id = project_id or "ia-test-494620"
        self.location_id = location_id or GEMINI_LOCATION
        self.model = model or GEMINI_MODEL
        self.instruction_path = instruction_path

        pricing = get_gemini_model_pricing(self.model)
        self.input_cost_per_m = pricing["input"]
        self.output_cost_per_m = pricing["output"]

        self.client = genai.Client(
            enterprise=True,
            project=self.project_id,
            location=self.location_id,
        )

        self.chat_session = None
        self.call_history: List[Dict[str, Any]] = []
        self.total_prompt_tokens = 0
        self.total_candidate_tokens = 0
        self.total_tokens = 0

    def start_chat(self, system_instruction: Optional[str] = None) -> None:
        """Initializes or resets a stateful chat session with system instructions."""
        instruction = system_instruction or load_system_instruction(self.instruction_path)
        config = types.GenerateContentConfig()
        if instruction:
            config.system_instruction = instruction

        self.chat_session = self.client.chats.create(model=self.model, config=config)
        print("🧠 New chat session initialized with system instruction and conversational memory.")

    def send_chat_message(
        self,
        content: Any,
        max_retries: int = 5,
        initial_backoff: float = 2.0,
    ) -> Any:
        """Sends a message to the active chat session with exponential backoff on HTTP 429."""
        if self.chat_session is None:
            self.start_chat()

        backoff = initial_backoff
        for attempt in range(1, max_retries + 1):
            try:
                response = self.chat_session.send_message(content)
                self._record_usage(getattr(response, "usage_metadata", None))
                return response
            except APIError as e:
                status_code = getattr(e, "code", None) or getattr(e, "status_code", None)
                msg = str(e)
                if (
                    status_code == 429 or "RESOURCE_EXHAUSTED" in msg or "429" in msg
                ) and attempt < max_retries:
                    print(
                        f"  ⚠️ Rate limit / quota reached (429 RESOURCE_EXHAUSTED). "
                        f"Retrying in {backoff:.1f}s (Attempt {attempt}/{max_retries})..."
                    )
                    time.sleep(backoff)
                    backoff *= 2.0
                else:
                    raise e
            except Exception as e:
                msg = str(e)
                if ("RESOURCE_EXHAUSTED" in msg or "429" in msg) and attempt < max_retries:
                    print(
                        f"  ⚠️ Rate limit / quota reached (429 RESOURCE_EXHAUSTED). "
                        f"Retrying in {backoff:.1f}s (Attempt {attempt}/{max_retries})..."
                    )
                    time.sleep(backoff)
                    backoff *= 2.0
                else:
                    raise e

    def _record_usage(self, usage_metadata: Any) -> None:
        if not usage_metadata:
            return

        prompt_tokens = getattr(usage_metadata, "prompt_token_count", 0) or 0
        candidate_tokens = getattr(usage_metadata, "candidates_token_count", 0) or 0
        total_tokens = getattr(usage_metadata, "total_token_count", 0) or 0

        call_prompt_cost = (prompt_tokens / 1_000_000) * self.input_cost_per_m
        call_candidate_cost = (candidate_tokens / 1_000_000) * self.output_cost_per_m
        call_total_cost = call_prompt_cost + call_candidate_cost

        self.total_prompt_tokens += prompt_tokens
        self.total_candidate_tokens += candidate_tokens
        self.total_tokens += total_tokens

        self.call_history.append(
            {
                "call_index": len(self.call_history) + 1,
                "prompt_tokens": prompt_tokens,
                "candidate_tokens": candidate_tokens,
                "total_tokens": total_tokens,
                "total_cost": call_total_cost,
            }
        )

    @staticmethod
    def prepare_multimedia_parts(links_str: Any) -> List[Any]:
        """Converts comma-separated GCS or HTTP(S) URIs into google.genai.types.Part objects."""
        if not links_str or pd.isna(links_str) or str(links_str).strip().lower() == "nan":
            return []

        parts: List[Any] = []
        links = [link.strip() for link in str(links_str).split(",") if link.strip()]
        manual_mapping = {
            ".py": "text/x-python",
            ".pdf": "application/pdf",
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".txt": "text/plain",
            ".csv": "text/csv",
        }

        for uri in links:
            if not (
                uri.startswith("gs://") or uri.startswith("http://") or uri.startswith("https://")
            ):
                continue

            mime_type = None
            for ext, m_type in manual_mapping.items():
                if uri.lower().endswith(ext):
                    mime_type = m_type
                    break

            if not mime_type:
                mime_type, _ = mimetypes.guess_type(uri)
            if not mime_type or mime_type == "application/octet-stream":
                mime_type = "text/plain"

            parts.append(types.Part.from_uri(file_uri=uri, mime_type=mime_type))

        return parts

    def print_metrics_summary(self) -> None:
        """Prints a formatted summary of token consumption and estimated USD costs."""
        call_count = len(self.call_history)
        if call_count == 0:
            print("No API transactions have occurred yet.")
            return

        mean_prompt = self.total_prompt_tokens / call_count
        mean_candidate = self.total_candidate_tokens / call_count
        mean_total = self.total_tokens / call_count

        total_prompt_cost = (self.total_prompt_tokens / 1_000_000) * self.input_cost_per_m
        total_candidate_cost = (self.total_candidate_tokens / 1_000_000) * self.output_cost_per_m
        total_cost = total_prompt_cost + total_candidate_cost

        print("\n" + "=" * 50)
        print(" 📊 GEMINI API USAGE & FINANCIAL METRICS")
        print("=" * 50)
        print(f"Total API Calls Executed: {call_count}")
        print("\n--- TOKEN TOTALS & MEANS ---")
        print(f"Total Tokens:      {self.total_tokens:,}")
        print(f"  └ Prompt Tokens:     {self.total_prompt_tokens:,}")
        print(f"  └ Candidate Tokens:  {self.total_candidate_tokens:,}")
        print(f"Mean Tokens / Call:    {round(mean_total, 2):,}")
        print(f"  └ Mean Prompt:       {round(mean_prompt, 2):,}")
        print(f"  └ Mean Candidates:   {round(mean_candidate, 2):,}")
        print("\n--- COST ESTIMATES (USD) ---")
        print(f"Prompt Cost:       ${total_prompt_cost:.6f}")
        print(f"Candidate Cost:    ${total_candidate_cost:.6f}")
        print(f"Total Cost:        ${total_cost:.6f}")
        print("=" * 50 + "\n")

    def log_metrics_to_bigquery(self, process_name: str) -> None:
        """Persists aggregated process usage metrics into BigQuery via UsageLogsRepository."""
        call_count = len(self.call_history)
        if call_count == 0:
            return

        total_prompt_cost = (self.total_prompt_tokens / 1_000_000) * self.input_cost_per_m
        total_candidate_cost = (self.total_candidate_tokens / 1_000_000) * self.output_cost_per_m
        total_cost = total_prompt_cost + total_candidate_cost

        try:
            from modules.usage_logs.repository import UsageLogsRepository

            usage_repo = UsageLogsRepository()
            usage_repo.create(
                process_name=process_name,
                model_name=self.model,
                amount_of_calls=call_count,
                context_tokens=self.total_prompt_tokens,
                output_tokens=self.total_candidate_tokens,
                total_tokens=self.total_tokens,
                context_cost=total_prompt_cost,
                output_cost=total_candidate_cost,
                total_cost=total_cost,
            )
            print(
                f"📊 Process usage logged to BigQuery table '{usage_repo.bq_repo.dataset_id}.{usage_repo.table_id}'."
            )
        except Exception as e:
            print(f"⚠️ Failed to log usage metrics to BigQuery: {e}")
