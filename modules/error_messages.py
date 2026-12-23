"""
Standardized error messages used across modules.
"""

ERR_MISSING_GCP_PROJECT = "GCP Project ID could not be resolved from ADC or environment variables."
ERR_MISSING_MS_GRAPH_CREDS = "Microsoft Graph credentials missing. Please configure MS_TENANT_ID, MS_CLIENT_ID, and MS_CLIENT_SECRET."
ERR_MISSING_MS_DRIVE_OR_EMAIL = "DRIVE_ITEM_ID or USER_EMAIL not provided for Microsoft Graph API."
ERR_MISSING_CLICKUP_ID_COL = "'CLICKUP ID' column not found in Excel worksheet."
ERR_MISSING_LIST_LOCATION = (
    "Either '--folder-id' or '--space-id' must be specified to create a ClickUp List."
)
ERR_NO_ACTIVE_LISTS = "No List ID provided and no active list mappings found in list_config.json."
ERR_MISSING_LOG_ID = "'--log-id' is required for this operation."
ERR_MISSING_FORGEJO_CREDS = "Forgejo credentials missing. Configure FORGIO_USERNAME/FORGIO_PASSWORD (or FORGIO_TOKEN) in .env."
ERR_MISSING_FORGEJO_CREDS = "Forgejo credentials missing. Configure FORGIO_USERNAME/FORGIO_PASSWORD (or FORGIO_TOKEN) in .env."
