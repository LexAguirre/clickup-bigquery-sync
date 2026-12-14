"""
CLI command definitions and handlers for Google Cloud Storage multimedia operations.
"""

import argparse

from modules.constants import DEFAULT_GCS_BUCKET
from modules.multimedia.service import clean_gcs_bucket_service, upload_gcs_service


def _handle_upload_gcs(args: argparse.Namespace) -> None:
    upload_gcs_service(
        folder_choice=args.folder,
        file_paths=args.files,
        dir_path=args.dir,
        bucket_name=args.bucket,
    )


def _handle_clean_gcs_bucket(args: argparse.Namespace) -> None:
    clean_gcs_bucket_service(
        bucket_name=args.bucket,
        exclude_folders=not args.include_folders,
    )


def register_commands(subparsers: argparse._SubParsersAction) -> None:
    """Registers GCS upload and bucket cleanup subcommands."""
    gcs_parser = subparsers.add_parser(
        "upload-gcs",
        help="Uploads local files or an entire folder to Google Cloud Storage bucket for multimedia ticket context",
    )
    gcs_parser.add_argument(
        "--folder",
        type=str,
        choices=["Codigo", "Imagenes_Capturas", "Transcripciones"],
        required=True,
        help="Destination folder in GCS bucket",
    )
    gcs_parser.add_argument(
        "--files", type=str, nargs="*", help="List of local file paths to upload"
    )
    gcs_parser.add_argument(
        "--dir", type=str, help="Directory path to scan and upload all files from"
    )
    gcs_parser.add_argument(
        "--bucket",
        type=str,
        default=DEFAULT_GCS_BUCKET,
        help=f"GCS Bucket name (default: {DEFAULT_GCS_BUCKET})",
    )
    gcs_parser.set_defaults(handler=_handle_upload_gcs)

    clean_parser = subparsers.add_parser(
        "clean-gcs-bucket",
        help="Deletes objects stored inside the specified Google Cloud Storage bucket",
    )
    clean_parser.add_argument(
        "--bucket",
        type=str,
        default=DEFAULT_GCS_BUCKET,
        help=f"GCS Bucket name (default: {DEFAULT_GCS_BUCKET})",
    )
    clean_parser.add_argument(
        "--include-folders",
        action="store_true",
        help="Also delete folder placeholder objects ending with '/'",
    )
    clean_parser.set_defaults(handler=_handle_clean_gcs_bucket)
