"""
Business logic for uploading multimedia context files to GCS and cleaning buckets.
"""

import os
from typing import List, Optional

from modules.constants import DEFAULT_GCS_BUCKET
from modules.multimedia.repository import GoogleStorageRepository


def upload_gcs_service(
    folder_choice: str,
    file_paths: Optional[List[str]] = None,
    dir_path: Optional[str] = None,
    bucket_name: str = DEFAULT_GCS_BUCKET,
) -> List[str]:
    """Uploads local files or an entire directory to a GCS bucket folder and prints gs:// URIs."""
    folder_mapping = {
        "Codigo": "Codigo",
        "Imagenes_Capturas": "Imagenes_Capturas",
        "Transcripciones": "Transcripciones",
    }
    target_folder = folder_mapping.get(folder_choice, folder_choice)
    gcs_repo = GoogleStorageRepository(bucket_name=bucket_name)

    files_to_upload: List[str] = []

    if dir_path:
        if os.path.isdir(dir_path):
            for entry in os.listdir(dir_path):
                full_p = os.path.join(dir_path, entry)
                if os.path.isfile(full_p) and not entry.startswith("."):
                    files_to_upload.append(full_p)
            print(f"📁 Scanned directory '{dir_path}': found {len(files_to_upload)} file(s).")
        else:
            print(f"❌ Directory not found: {dir_path}")
            return []

    if file_paths:
        for f in file_paths:
            if f not in files_to_upload:
                files_to_upload.append(f)

    if not files_to_upload:
        print("⚠️ No files provided to upload.")
        return []

    print(
        f"\n📤 Starting upload of {len(files_to_upload)} file(s) "
        f"to '{target_folder}' folder in GCS bucket '{bucket_name}'..."
    )
    uploaded_uris = gcs_repo.upload_to_bucket(
        folder_name=target_folder, files_to_upload=files_to_upload
    )

    if uploaded_uris:
        uris_csv = ", ".join(uploaded_uris)
        print("\n" + "=" * 70)
        print("📋 GCS URIs (ready to copy into Excel):")
        print(uris_csv)
        print("=" * 70 + "\n")
    return uploaded_uris


def clean_gcs_bucket_service(
    bucket_name: str = DEFAULT_GCS_BUCKET,
    exclude_folders: bool = True,
) -> None:
    """Deletes stored files inside the specified GCS bucket."""
    gcs_repo = GoogleStorageRepository(bucket_name=bucket_name)
    gcs_repo.delete_files_in_bucket(exclude_folders=exclude_folders)
