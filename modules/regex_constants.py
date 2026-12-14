"""
Shared regular expression patterns used across modules.
"""

import re

# Matches non-alphanumeric characters (except underscores) for BigQuery / Datastore IDs
NON_ALPHANUMERIC_UNDERSCORE_PATTERN = re.compile(r"[^a-zA-Z0-9_]")

# Collapses consecutive underscores into a single underscore
MULTIPLE_UNDERSCORES_PATTERN = re.compile(r"_+")

# Matches disallowed filename characters for GCS uploads
DISALLOWED_FILENAME_CHARS_PATTERN = re.compile(r"[^a-zA-Z0-9_\-]")

# Extracts numeric IDs from Excel dependency strings (e.g., "1, 2, 15")
NUMERIC_DEPENDENCY_IDS_PATTERN = re.compile(r"\d+")
