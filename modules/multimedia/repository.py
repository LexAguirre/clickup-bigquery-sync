"""
Google Cloud Storage Repository for uploading sanitized multimedia files and cleaning buckets.
"""

import os
import unicodedata
from typing import List, Optional

from google.cloud import storage

from modules.config import GCP_PROJECT_ID
from modules.constants import DEFAULT_GCS_BUCKET
from modules.regex_constants import DISALLOWED_FILENAME_CHARS_PATTERN


class GoogleStorageRepository:
    """Handles operations with Google Cloud Storage bucket (Upload and Delete)."""

    def __init__(
        self,
        bucket_name: str = DEFAULT_GCS_BUCKET,
        project_id: Optional[str] = GCP_PROJECT_ID,
    ):
        self.bucket_name = bucket_name
        self.project_id = project_id
        self.storage_client = storage.Client(project=self.project_id)
        self.bucket = self.storage_client.bucket(self.bucket_name)

    @staticmethod
    def sanitize_filename(filename: str) -> str:
        """Removes accents, special characters, and replaces spaces with underscores."""
        name, extension = os.path.splitext(filename)
        normalized_name = unicodedata.normalize("NFKD", name)
        accentless_name = "".join([c for c in normalized_name if not unicodedata.combining(c)])
        spaceless_name = accentless_name.replace(" ", "_")
        clean_name = DISALLOWED_FILENAME_CHARS_PATTERN.sub("", spaceless_name)
        return f"{clean_name}{extension.lower()}"

    def upload_to_bucket(self, folder_name: str, files_to_upload: List[str]) -> List[str]:
        """Uploads local files to a folder inside the GCS bucket and returns gs:// URIs."""
        uploaded_uris: List[str] = []
        for file_path in files_to_upload:
            if not os.path.isfile(file_path):
                print(f"⚠️ File not found: {file_path}")
                continue

            raw_file_name = os.path.basename(file_path)
            file_name = self.sanitize_filename(raw_file_name)
            destination_blob_name = f"{folder_name}/{file_name}"
            blob = self.bucket.blob(destination_blob_name)

            try:
                blob.upload_from_filename(file_path)
                gs_uri = f"gs://{self.bucket_name}/{destination_blob_name}"
                uploaded_uris.append(gs_uri)
                print(f"✅ File '{raw_file_name}' uploaded successfully as '{file_name}'.")
                print(f"   Cloud Storage URI: {gs_uri}")
            except Exception as e:
                print(f"❌ Error uploading file '{raw_file_name}': {e}")
        return uploaded_uris

    def delete_files_in_bucket(self, exclude_folders: bool = True) -> None:
        """Deletes objects stored inside the configured GCS bucket."""
        print(f"\n🔄 Cleaning up bucket '{self.bucket_name}'...")
        blobs = self.bucket.list_blobs()
        deleted_count = 0

        for blob in blobs:
            if exclude_folders and blob.name.endswith("/"):
                continue
            try:
                blob.delete()
                print(f"   🗑️ Deleted blob: {blob.name}")
                deleted_count += 1
            except Exception as e:
                print(f"   ⚠️ Error deleting blob '{blob.name}': {e}")

        print(f"✨ Cleanup finished. {deleted_count} files deleted.")
