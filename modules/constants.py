"""
Global constants, status mappings, progress rules, and model pricing tables.
"""

from typing import Dict

# Excel Status -> ClickUp Status mapping
STATUS_MAP_EXCEL_TO_CLICKUP: Dict[str, str] = {
    "PENDIENTE": "pendiente",
    "PENDING": "pendiente",
    "EN PROCESO": "en proceso",
    "IN PROGRESS": "en proceso",
    "TESTING": "testing",
    "DOCUMENTANDO": "documentando",
    "TICKETS": "tickets",
    "STOPPER D&A": "stopper d&a",
    "BLOQUEADO": "bloqueado",
    "BLOCKED": "bloqueado",
    "EN REVISIÓN (QA)": "en revisión (qa)",
    "EN REVISION (QA)": "en revisión (qa)",
    "QA": "en revisión (qa)",
    "DEV": "dev",
    "DESARROLLO": "dev",
    "READY TO PUBLISH": "ready to publish",
    "RECHAZADO": "rechazado",
    "FINALIZADO": "finalizado",
    "DONE": "finalizado",
    "COMPLETADO": "finalizado",
}

# ClickUp Status -> Excel Status mapping
STATUS_MAP_CLICKUP_TO_EXCEL: Dict[str, str] = {
    "pending": "PENDIENTE",
    "pendiente": "PENDIENTE",
    "in progress": "EN PROCESO",
    "en proceso": "EN PROCESO",
    "en curso": "EN PROCESO",
    "testing": "TESTING",
    "documentando": "DOCUMENTANDO",
    "tickets": "TICKETS",
    "stopper d&a": "STOPPER D&A",
    "bloqueado": "BLOQUEADO",
    "blocked": "BLOQUEADO",
    "en revisión (qa)": "EN REVISIÓN (QA)",
    "en revision (qa)": "EN REVISION (QA)",
    "qa": "EN REVISION (QA)",
    "dev": "DEV",
    "desarrollo": "DEV",
    "ready to publish": "READY TO PUBLISH",
    "rechazado": "RECHAZADO",
    "finalizado": "FINALIZADO",
    "done": "FINALIZADO",
    "completed": "COMPLETADO",
    "completado": "COMPLETADO",
    "complete": "COMPLETADO",
}

# Standard Status -> Progress % (0.0 to 1.0)
STATUS_PROGRESS_MAP: Dict[str, float] = {
    "TICKETS": 0.0,
    "PENDIENTE": 0.0,
    "EN PROCESO": 0.20,
    "TESTING": 0.40,
    "DOCUMENTANDO": 0.60,
    "DEV": 0.70,
    "EN REVISIÓN (QA)": 0.80,
    "EN REVISION (QA)": 0.80,
    "READY TO PUBLISH": 0.95,
    "FINALIZADO": 1.0,
    "COMPLETADO": 1.0,
}

# Gemini AI Pricing Rates per 1,000,000 Tokens (USD)
GEMINI_MODEL_PRICING: Dict[str, Dict[str, float]] = {
    "gemini-3.5-flash-lite": {"input": 0.30, "output": 2.50},
    "gemini-3.1-flash-lite": {"input": 0.25, "output": 1.50},
    "gemini-3.5-flash": {"input": 0.30, "output": 2.50},
    "gemini-3.8-flash": {"input": 0.30, "output": 2.50},
    "gemini-2.5-flash": {"input": 0.30, "output": 2.50},
    "gemini-2.5-flash-lite": {"input": 0.10, "output": 0.40},
    "gemini-2.5-pro": {"input": 1.25, "output": 10.00},
    "gemini-1.5-flash": {"input": 0.075, "output": 0.30},
    "gemini-1.5-flash-8b": {"input": 0.0375, "output": 0.15},
    "gemini-1.5-pro": {"input": 1.25, "output": 5.00},
}

DEFAULT_GCS_BUCKET: str = "pm_clickup_data"
DEFAULT_USAGE_LOGS_TABLE: str = "gemini_process_usage_logs"
DEFAULT_EXCEL_SHEET: str = "Tareas"
EXTRA_TASK_SHEETS: tuple[str, ...] = ("Secundarias", "Tickets")
