#!/usr/bin/env python3
"""Read-only OMP transcript audit. Emit aggregates and locators, never transcript bodies."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sys

UTC = timezone.utc
PATTERNS = {
    "shell_output_trimming": re.compile(r"\|\s*(?:head|tail)\b"),
    "shell_sleep": re.compile(r"(?<![\w-])sleep\s+\d"),
    "fleet_exec_candidate": re.compile(r"\bfleet exec\b"),
    "ssh_file_command_candidate": re.compile(r"\bssh\s+[\w.@-]+\s+['\"]?\s*(?:sudo\s+)?(?:cat|sed -n|head|tail|ls)\b"),
}
CORRECTION = re.compile(r"\b(?:i (?:already )?(?:told|asked) you|you keep|why did you stop|don['’]?t (?:ask|run|use|stop)|do not (?:use|run)|oververify|oververifying|not what i asked)\b", re.I)


def timestamp(value):
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value / 1000, UTC)
        except (ValueError, OverflowError, OSError):
            return None
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
        except ValueError:
            pass
    return None


def text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text" and isinstance(p.get("text"), str))
    return ""


def excluded(value, projects):
    """Match paths or project segments, including OMP's hyphen-encoded project folder."""
    value = str(value).replace("\\", "/").casefold()
    for project in projects:
        project = project.replace("\\", "/").rstrip("/").casefold()
        if "/" in project:
            if project in value or project.replace("/", "-") in value:
                return True
        elif re.search(r"(?:^|[/\-])" + re.escape(project) + r"(?:$|[/\-])", value):
            return True
    return False


def error_class(body):
    if any(s in body for s in ("never displayed", "not fully displayed", "display column cap")):
        return "unread_or_truncated_anchor"
    if "Placeholder tag" in body:
        return "placeholder_tag"
    if any(s in body for s in ("current tag", "current file hashes", "header needs")) or "stale" in body.lower():
        return "tag_or_header_rejection"
    if "File not found" in body:
        return "missing_file"
    return "other"


def audit(root, since, until, projects=(), excluded_sessions=(), include_subagents=False, examples=3):
    root = Path(root).expanduser().resolve()
    if not root.is_dir():
        raise ValueError("transcript root is not a directory")
    if until <= since:
        raise ValueError("until must be later than since")
    if any(not p.strip() for p in projects):
        raise ValueError("excluded projects must not be empty")
    counts = Counter()
    session_files = set()
    calls, results, users = {}, {}, {}
    evidence = defaultdict(list)

    def record(category, locator):
        if len(evidence[category]) < examples:
            evidence[category].append(locator)

    for path in sorted(root.rglob("*.jsonl")):
        counts["files_discovered"] += 1
        relative = path.relative_to(root)
        if excluded(relative, projects):
            counts["files_excluded_project"] += 1
            continue
        if any(s in str(relative) for s in excluded_sessions):
            counts["files_excluded_session"] += 1
            continue
        is_subagent = len(relative.parts) > 2
        if is_subagent and not include_subagents:
            counts["files_excluded_subagent"] += 1
            continue
        try:
            # Check metadata before processing messages. No body from an excluded cwd is mined.
            with path.open(encoding="utf-8") as stream:
                header = None
                for _, line in zip(range(32), stream):
                    try:
                        row = json.loads(line)
                    except (ValueError, TypeError):
                        continue
                    if isinstance(row, dict) and row.get("type") == "session":
                        header = row
                        break
            if header is not None and excluded(header.get("cwd", ""), projects):
                counts["files_excluded_project"] += 1
                continue
            counts["files_scanned"] += 1
            session_id = str((header or {}).get("id") or relative)
            with path.open(encoding="utf-8") as stream:
                for line_number, line in enumerate(stream, 1):
                    try:
                        row = json.loads(line)
                    except ValueError:
                        counts["malformed_lines"] += 1
                        continue
                    if not isinstance(row, dict) or row.get("type") != "message":
                        continue
                    message = row.get("message")
                    if not isinstance(message, dict):
                        continue
                    when = timestamp(row.get("timestamp")) or timestamp(message.get("timestamp"))
                    if when is None:
                        counts["messages_without_timestamp"] += 1
                        continue
                    if not since <= when < until:
                        continue
                    session_files.add(str(path))
                    locator = {"path": str(path), "line": line_number, "event_id": row.get("id"), "timestamp": when.isoformat()}
                    role = message.get("role")
                    content = message.get("content")
                    if role == "user" and not is_subagent:
                        body = text(content).strip()
                        # Exclude transport notices, not ordinary human messages.
                        if not body or body.startswith(("<system", "The user answered on Telegram.")):
                            continue
                        key = row.get("id") or (session_id, line_number)
                        if key in users:
                            counts["duplicate_user_messages"] += 1
                            continue
                        users[key] = locator
                        category = None
                        if re.fullmatch(r"continue[.!?]*", body, re.I):
                            category = "bare_continue"
                        elif re.fullmatch(r"eta\??", body, re.I):
                            category = "bare_eta"
                        elif CORRECTION.search(body):
                            category = "correction_candidate"
                        if category:
                            counts[category] += 1
                            record(category, locator)
                    elif role == "assistant" and isinstance(content, list):
                        for index, part in enumerate(content):
                            if not isinstance(part, dict) or part.get("type") != "toolCall":
                                continue
                            key = part.get("id") or (session_id, row.get("id") or line_number, index)
                            if key in calls:
                                counts["duplicate_tool_calls"] += 1
                                continue
                            name = part.get("name", "unknown")
                            calls[key] = name
                            args = part.get("arguments")
                            if name == "bash" and isinstance(args, dict) and isinstance(args.get("command"), str):
                                command = args["command"]
                                for category, pattern in PATTERNS.items():
                                    if pattern.search(command):
                                        counts[category] += 1
                                        record(category, locator)
                    elif role == "toolResult" and message.get("toolCallId"):
                        key = message["toolCallId"]
                        if key in results:
                            counts["duplicate_tool_results"] += 1
                            continue
                        results[key] = (message.get("isError") is True, error_class(text(content)), locator)
        except OSError:
            counts["unreadable_files"] += 1

    by_tool = Counter(calls.values())
    result_counts, error_counts, edit_errors = Counter(), Counter(), Counter()
    for key, (failed, category, locator) in results.items():
        if key not in calls:
            counts["unmatched_tool_results"] += 1
            continue
        name = calls[key]
        result_counts[name] += 1
        if failed:
            error_counts[name] += 1
            if name == "edit":
                edit_errors[category] += 1
                record("edit_" + category, locator)
    return {
        "scope": {"source": "omp_jsonl", "root": str(root), "since_inclusive": since.isoformat(), "until_exclusive": until.isoformat(), "excluded_projects": list(projects), "excluded_sessions": list(excluded_sessions), "include_subagents": include_subagents},
        "counts": dict(counts), "session_files_in_window": len(session_files), "unique_user_messages": len(users),
        "tool_calls": dict(by_tool), "matched_tool_results": dict(result_counts), "tool_errors": dict(error_counts),
        "edit_error_classes": dict(edit_errors), "evidence": dict(evidence),
        "limitations": ["Bash matches and user corrections are candidates, not proven violations.", "Subagent user turns never count as human corrections; smoke sessions require explicit exclusions.", "Deduplication uses event/call IDs, not command text. ID-less records cannot be deduplicated across copied sessions.", "The reader does not evaluate text/code, contact models, or emit transcript bodies.", "Project exclusions use paths and header cwd, not semantic topic classification; encoded names can conservatively over-exclude.", "A currently written session is not a stable snapshot. Exclude the audit session or scan a frozen copy."],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.home() / ".omp/agent/sessions")
    parser.add_argument("--since", required=True, help="inclusive ISO date or timestamp (UTC unless offset supplied)")
    parser.add_argument("--until", help="exclusive ISO date or timestamp; default: tomorrow at 00:00 UTC")
    parser.add_argument("--exclude-project", action="append", default=[], help="repeatable project segment or path, checked before mining")
    parser.add_argument("--exclude-session", action="append", default=[], help="repeatable path/ID substring; include the current audit")
    parser.add_argument("--include-subagents", action="store_true", help="include their tool activity, never their user briefs as corrections")
    parser.add_argument("--examples", type=int, default=3, help="maximum evidence locators per category (no body text)")
    args = parser.parse_args()
    since = timestamp(args.since)
    until = timestamp(args.until) if args.until else datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    if since is None or until is None or args.examples < 0 or any(not s for s in args.exclude_session):
        parser.error("supply valid dates, nonempty exclusions, and a nonnegative example count")
    try:
        result = audit(args.root, since, until, args.exclude_project, args.exclude_session, args.include_subagents, args.examples)
    except ValueError as error:
        parser.error(str(error))
    json.dump(result, sys.stdout, indent=2)
    print()


if __name__ == "__main__":
    main()
