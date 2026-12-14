"""
Helper formatters and parsers specific to ClickUp API payloads.
"""

import json
from typing import Any, Dict, List


def format_tags(tags_data: List[Dict[str, Any]]) -> str:
    """Formats ClickUp task tags list into a comma-separated string."""
    if not tags_data or not isinstance(tags_data, list):
        return ""
    tag_names = []
    for tag in tags_data:
        if isinstance(tag, dict) and tag.get("name"):
            tag_names.append(str(tag.get("name")).strip())
        elif isinstance(tag, str) and tag.strip():
            tag_names.append(tag.strip())
    return ", ".join(tag_names)


def format_assignees(assignees_data: List[Dict[str, Any]]) -> Dict[str, str]:
    """Formats task assignees into comma-separated strings for names and emails."""
    names = []
    emails = []

    for user in assignees_data:
        if isinstance(user, dict):
            username = user.get("username") or user.get("name")
            email = user.get("email")
            if username:
                names.append(username.strip())
            if email:
                emails.append(email.strip())

    return {
        "names": ", ".join(names) if names else "",
        "emails": ", ".join(emails) if emails else "",
    }


def parse_task_comments(comments_data: List[Dict[str, Any]], max_comments: int = 3) -> List[str]:
    """Parses raw ClickUp comment objects into formatted comment strings."""
    comments_list = []
    for comment in comments_data[:max_comments]:
        comment_text = comment.get("comment_text", "").strip()
        comment_user = comment.get("user", {}).get("username", "Unknown User")
        comments_list.append(f"💬 {comment_user}: {comment_text}")
    return comments_list


def parse_task_dependencies(dependencies_data: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Parses ClickUp task dependencies into structured blocking / depends_on strings."""
    depends_on_list = []
    blocking_list = []

    for dep in dependencies_data:
        dep_task_id = dep.get("task_id")
        depends_on_id = dep.get("depends_on")

        if depends_on_id and depends_on_id != dep_task_id:
            depends_on_list.append(str(depends_on_id))
        elif dep_task_id:
            blocking_list.append(str(dep_task_id))

    return {
        "depends_on_ids": ", ".join(depends_on_list) if depends_on_list else None,
        "blocking_ids": ", ".join(blocking_list) if blocking_list else None,
        "raw_dependencies": json.dumps(dependencies_data, ensure_ascii=False)
        if dependencies_data
        else None,
    }
