"""YouTube Studio's comment answers as plain dictionaries. No network and no browser here.

Studio tells a time only as "2 months ago", so an exact one has to come from elsewhere. The id of a reply is
"<comment id>.<key of the comment><key of the reply>", and a key is 11 characters that begin with the time. This is not documented:
it was measured on 1395 public comments of all ages, which also fixed the starting point to within 42 seconds.
A comment nobody answered has no key, so its time is as rough as Studio's words.
"""

import re
from datetime import datetime, timezone
from urllib.parse import urlparse

from inbox_automation import InboxError

DIGITS = "-0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ_abcdefghijklmnopqrstuvwxyz"  # base 64 in the order of ASCII, so keys sort by time
KEYS = re.compile(r"[A-Za-z0-9_-]{22}")
BELOW_A_MILLISECOND = 23  # bits
KEY_IS_OFF = 60_000  # milliseconds; the starting point is known to within about 42 seconds
STARTING_POINT = 194_357_134_000  # milliseconds since 1970
AGO = re.compile(r"\s*(\d+) (second|minute|hour|day|week|month|year)s? ago")
LENGTH = {"second": 1, "minute": 60, "hour": 3600, "day": 86_400, "week": 604_800, "month": 2_629_800, "year": 31_557_600}


def moment(key: str) -> int:
    """The milliseconds a key begins with."""
    value = 0
    for character in key:
        value = value * 64 + DIGITS.index(character)
    return (value >> BELOW_A_MILLISECOND) + STARTING_POINT


def moments(comment_id: str) -> tuple[int, int] | None:
    """When the comment and this reply to it were written. A comment's own id says nothing."""
    _, reply, keys = comment_id.partition(".")
    if not reply:
        return None
    if not KEYS.fullmatch(keys):
        raise InboxError("PAGE_CHANGED", "YouTube changed the ids of its replies.", 3)
    return moment(keys[:11]), moment(keys[11:])


def written(raw: dict, exact: int | None, now: int) -> int | None:
    """The exact time as long as it agrees with Studio's words; replies older than about ten years carry another one."""
    said = AGO.match(words(raw.get("publishedTimeText")))
    if not said:
        return exact
    unit = LENGTH[said[2]] * 1000
    about = now - int(said[1]) * unit
    apart = unit + KEY_IS_OFF
    return exact if exact and about - unit - apart <= exact <= about + apart else about


def iso(milliseconds: int | None) -> str | None:
    return milliseconds and datetime.fromtimestamp(milliseconds // 1000, timezone.utc).isoformat().replace("+00:00", "Z")


def words(node) -> str:
    """A text is either one string or a row of pieces."""
    node = node or {}
    return node.get("simpleText") or "".join(run.get("text") or "" for run in node.get("runs") or [])


def section(answer: dict) -> dict:
    """The part of an answer that holds comments: the start of a list, its next page, or the next page of one thread's replies."""
    ahead = answer.get("continuationContents") or {}
    return (answer.get("contents") or {}).get("itemSectionRenderer") or ahead.get("itemSectionContinuation") or ahead.get("commentRepliesContinuation") or {}


def following(node) -> str | None:
    """Where a list goes on."""
    return next((c["nextContinuationData"].get("continuation") for c in (node or {}).get("continuations") or [] if c.get("nextContinuationData")), None)


def threads(node) -> list[dict]:
    """The comment threads of one page. Notices and dividers stand between them."""
    found = [item.get("commentThreadRenderer") for item in (node or {}).get("contents") or []]
    return [thread for thread in found if thread and top(thread).get("commentId")]


def top(thread: dict) -> dict:
    return (thread.get("comment") or {}).get("commentRenderer") or {}


def replies(node) -> list[dict]:
    items = [*((node or {}).get("contents") or []), *((node or {}).get("teaserContents") or [])]
    return [item["commentRenderer"] for item in items if (item.get("commentRenderer") or {}).get("commentId")]


def shown_replies(thread: dict) -> dict:
    return (thread.get("replies") or {}).get("commentRepliesRenderer") or {}


def person(raw: dict, me: str) -> dict:
    name = words(raw.get("authorText"))
    channel = urlparse(((raw.get("authorEndpoint") or {}).get("urlEndpoint") or {}).get("url") or "").path.rstrip("/").rpartition("/")[2]
    return {"id": me if raw.get("authorIsChannelOwner") else channel or name, "handle": name[1:] if name.startswith("@") else "", "name": name or "YouTube"}


def attachments(raw: dict) -> list[dict]:
    found = [{"kind": "audio", "name": None}] if raw.get("voiceReplyContainerViewModel") else []
    if any("imageattachment" in key.lower() for key in raw):
        found.append({"kind": "image", "name": None})
    # A comment with nothing to read is of a kind this version does not know.
    return found or ([] if text_of(raw) else [{"kind": "other", "name": None}])


def text_of(raw: dict) -> str:
    voice = raw.get("voiceReplyContainerViewModel") or {}
    voice = voice.get("voiceReplyContainerViewModel") or voice
    spoken = voice.get("transcriptText")
    return words(raw.get("contentText")) or (spoken if isinstance(spoken, str) else words(spoken))


def message(raw: dict, me: str, now: int, first: int | None = None) -> dict:
    """The comment itself stands before all replies: its id begins with 0, because no exact time of it is known until someone answers (first)."""
    known, sender = moments(raw["commentId"]), person(raw, me)
    return {"id": f"{known[1] if known else 0}.{raw['commentId']}", "sender": sender, "outgoing": bool(me) and sender["id"] == me,
            "text": text_of(raw), "subject": None, "created_at": iso(written(raw, known[1] if known else first, now)),
            "edited": "(" in words(raw.get("publishedTimeText")),  # "2 days ago (edited)"
            "deleted": False, "attachments": attachments(raw)}


def messages(comment: dict, answers: list[dict], me: str, now: int) -> list[dict]:
    """A comment and its replies, the newest first."""
    first = next((moments(raw["commentId"])[0] for raw in answers), None)
    return sorted((message(raw, me, now, first) for raw in (comment, *answers)), key=place, reverse=True)


def place(item: dict) -> tuple[int, str]:
    """Where a message stands in its conversation."""
    sent, _, name = item["id"].partition(".")
    return int(sent), name


def can_reply(thread: dict) -> bool:
    """The page draws the Reply button from the same field."""
    return bool(top(thread).get("replyCreateEndpoint"))


def conversation(thread: dict, me: str, now: int) -> dict:
    """A comment with its replies. Everyone may read it and anyone may answer, so it is a group."""
    first = top(thread)
    items = messages(first, replies(shown_replies(thread)), me, now)
    last, author = items[0], items[-1]["sender"]
    others = {item["sender"]["id"]: item["sender"] for item in reversed(items) if not item["outgoing"]}
    video = words(((first.get("videoThumbnail") or {}).get("commentVideoThumbnailRenderer") or {}).get("title"))
    return {"id": first["commentId"], "title": " · ".join(filter(None, (author["name"], video))), "group": True,
            "participants": list(others.values()) or [author],
            "unread": 0,  # Studio keeps no mark of what was read
            "can_reply": can_reply(thread), "folder": "inbox", "updated_at": last["created_at"], "last_message": last}
