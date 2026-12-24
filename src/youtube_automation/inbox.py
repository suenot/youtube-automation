"""Comments under your own YouTube videos, and public replies to them, through YouTube Studio in your own browser session.

Every comment thread is one conversation: the comment, then its replies. Reading asks what Studio's own Comments page asks and changes nothing.
A reply goes through the page itself: its Reply button, its field and one click. Everyone on YouTube can read it.
"""

import asyncio
import json
import re
import time
from functools import partial
from urllib.parse import quote, urlparse

from inbox_automation import Client, InboxError, Network, before_time, page_size
from inbox_automation.browser import one
from inbox_automation.cli import main as run
from inbox_automation.client import PAGE, accepted_message
from playwright.async_api import Error as PageError

from . import human
from . import inbox_parse as parse

STUDIO = "https://studio.youtube.com"
ASK, REPLY = "/youtubei/v1/comment/get_comments", "/youtubei/v1/comment/create_comment_reply"
# The page to choose a channel, which goes on to Studio. Signed out, YouTube asks to sign in first and comes back to it.
CHOOSE_CHANNEL = "https://www.youtube.com/channel_switcher?next=" + quote(STUDIO + "/", safe="")
CHANNEL = re.compile(r"/channel/(UC[A-Za-z0-9_-]{22})(?:/|$)")
COMMENT_ID = re.compile(r"[A-Za-z0-9_-]{10,64}")

REPLIES = 100  # replies that come with a thread; the rest is asked for page by page
MOST_PAGES = 60  # of one thread's replies
ANSWER_WITHIN = 20  # seconds for one whole answer
PASSING = 5  # seconds a sign-in may take to pass through Google's other pages
SIGNATURE_LASTS = 30 * 60  # seconds; the page signs its requests with the time
LOOK_AGAIN = 180  # seconds; Studio never refreshes its list of comments by itself

FETCH = """async ([url, headers, body, limit]) => {
  const answer = await fetch(url, {method: 'POST', headers, body, credentials: 'include', signal: AbortSignal.timeout(limit)});
  return [answer.status, await answer.text()];
}"""
CHANNEL_NAME = "() => (document.querySelector('ytcp-navigation-drawer #entity-name')?.textContent || '').trim()"


def channel_of(url: str) -> str | None:
    address = urlparse(url)
    found = CHANNEL.match(address.path) if f"{address.scheme}://{address.netloc}" == STUDIO else None
    return found and found[1]


def blocked(url: str) -> InboxError | None:
    address = urlparse(url)
    if address.netloc == urlparse(STUDIO).netloc:
        return None
    if address.netloc == "accounts.google.com" and "challenge" not in address.path:
        return InboxError("SIGNED_OUT", "Google ended this session; run login again.")
    return InboxError("CHALLENGE", "YouTube shows another page instead of Studio; run login again and finish it in the window.")


def conversation_id(value: str) -> str:
    if not isinstance(value, str) or not COMMENT_ID.fullmatch(value):
        raise InboxError("INVALID_CONVERSATION", "Take the conversation id from the conversations list.")
    return value


def called(request) -> str:
    return urlparse(request.url).path if request.method == "POST" else ""


class YouTube(Client):
    def __init__(self, context, timeout=45):
        self.context, self.timeout = context, timeout
        self.page, self.me, self.handle, self.name = None, None, "", ""
        self.headers, self.asker, self.signed_at = {}, None, 0.0
        self._seen, self._tasks = asyncio.Event(), set()

    async def open(self):
        """Open the comments of the active channel and learn how the page asks for them."""
        self.page = self.context.pages[0] if self.context.pages else await self.context.new_page()
        self.page.on("response", self._watch)
        await self._go(STUDIO)
        await self._until(lambda: channel_of(self.page.url), "which channel is active")
        self.me = channel_of(self.page.url)
        await self._sign()
        self.name = await self.page.evaluate(CHANNEL_NAME) or self.me
        return self

    async def _go(self, url):
        await self.page.goto(url, wait_until="domcontentloaded", timeout=self.timeout * 1000)

    async def _sign(self):
        """Load the comments page, so that it asks with a new signature."""
        self.asker = None
        await self._go(f"{STUDIO}/channel/{self.me}/comments/inbox")
        await self._until(lambda: self.asker, "how it asks for comments")

    async def _until(self, known, what):
        started = time.monotonic()
        while not known():
            spent, error = time.monotonic() - started, blocked(self.page.url)
            if error and spent > PASSING:
                raise error
            if spent > self.timeout:
                raise InboxError("PAGE_CHANGED", f"YouTube Studio did not say {what}.", 3)
            self._seen.clear()
            try:
                await asyncio.wait_for(self._seen.wait(), 0.5)
            except TimeoutError:
                pass

    def _watch(self, response):
        if response.status == 200 and called(response.request) == ASK:
            task = asyncio.ensure_future(self._learn(response.request))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def _learn(self, request):
        """Keep the newest signature the page made itself."""
        try:
            headers, asker = await request.all_headers(), json.loads(request.post_data or "{}").get("context")
        except Exception:
            return  # the page moved on; it will ask again
        if not asker or headers.get("authorization") == self.headers.get("authorization") and self.asker:
            return  # a request of this module
        self.headers = {k: v for k, v in headers.items() if k in {"authorization", "content-type"} or k.startswith("x-")}
        # Times come as words ("2 months ago"), so they are asked for in the one language this package reads.
        self.asker, self.signed_at = {**asker, "client": {**(asker.get("client") or {}), "hl": "en"}}, time.monotonic()
        self._seen.set()

    async def shown(self) -> str:
        error = blocked(self.page.url)
        if error:
            raise error
        return str(int(time.time() // LOOK_AGAIN))

    async def _ask(self, **question) -> dict:
        """What the page itself asks, with the page's own signature."""
        fresh = time.monotonic() - self.signed_at < SIGNATURE_LASTS
        for attempt in range(2):
            if not fresh:
                await self._sign()
            body = json.dumps({"context": self.asker, **question})
            status, text = await self.page.evaluate(FETCH, [f"{STUDIO}{ASK}?alt=json", self.headers, body, ANSWER_WITHIN * 1000])
            fresh = status not in {401, 403}
            if fresh:
                break
        else:
            raise InboxError("SIGNED_OUT", "Google ended this session; run login again.")
        if status == 429:
            raise InboxError("RATE_LIMITED", "YouTube asks to slow down; try again later.", 3)
        try:
            answer = json.loads(text)
        except ValueError:
            answer = None
        if status >= 400 or not isinstance(answer, dict):
            raise InboxError("YOUTUBE_ERROR", f"YouTube answered with status {status}.", 3)
        return parse.section(answer)

    async def _list(self, **only) -> dict:
        """The start of a list of threads, the newest first."""
        return await self._ask(channelId=self.me, searchQuery="", sortOrder="NEWEST", maxReplies=REPLIES, moderationState="PUBLISHED",
                               commentsFilter={"sortBy": "SORT_BY_NEWEST"} | {name: {"values": [value]} for name, value in only.items()})

    async def conversations(self, limit=PAGE) -> list[dict]:
        limit, found, now = page_size(limit), {}, int(time.time() * 1000)

        def take(page):
            for thread in parse.threads(page):
                found[parse.top(thread)["commentId"]] = parse.conversation(thread, self.me, now)  # the latest answer is the freshest

        page = await self._list()
        take(page)
        while len(found) < limit and (ahead := parse.following(page)):
            size, page = len(found), await self._ask(continuation=ahead)
            take(page)
            if len(found) == size:
                break
        # A new reply may stand under a comment too old for the pages above.
        take(await self._list(commentCategoryIn="COMMENT_CATEGORY_NEEDS_FOLLOW_UP"))
        # Comments with the same words for their time stay in Studio's order.
        return sorted(found.values(), key=lambda c: c["updated_at"] or "", reverse=True)[:limit]

    async def _thread(self, conversation: str) -> dict:
        page = await self._list(commentIdIn=conversation_id(conversation))
        thread = next((t for t in parse.threads(page) if parse.top(t)["commentId"] == conversation), None)
        if not thread:
            raise InboxError("CONVERSATION_NOT_FOUND", "This channel has no such comment.", 3)
        return thread

    async def messages(self, conversation: str, limit=PAGE, before: str | None = None) -> list[dict]:
        """Newest first."""
        size, moment = page_size(limit), before_time(before)
        thread = await self._thread(conversation)
        # Studio does not promise an order of replies, so all of them are read before any is left out.
        page, found = parse.shown_replies(thread), {}
        for _ in range(MOST_PAGES):
            known = len(found)
            for raw in parse.replies(page):
                found.setdefault(raw["commentId"], raw)
            ahead = parse.following(page)
            if not ahead or page is not parse.shown_replies(thread) and len(found) == known:
                break
            page = await self._ask(continuation=ahead)
        items = parse.messages(parse.top(thread), list(found.values()), self.me, int(time.time() * 1000))
        if before:
            items = [item for item in items if parse.place(item) < (moment, before.partition(".")[2])]
        return items[:size]

    async def send(self, conversation: str, text: str, before_send) -> dict | None:
        """Write the reply in the page and click Reply once. Without before_send everything but the click is checked."""
        if not parse.can_reply(await self._thread(conversation)):
            raise InboxError("CANNOT_REPLY", "YouTube takes no reply to this comment.", 3)
        only = json.dumps([{"name": "COMMENTS_ID", "value": {"ids": [conversation]}}], separators=(",", ":"))
        await self._go(f"{STUDIO}/channel/{self.me}/comments/inbox?filter={quote(only, safe='')}")
        comment = self.page.locator(f'ytcp-comment#comment[comment-id="{conversation}"]')
        try:
            await comment.first.wait_for(state="visible", timeout=self.timeout * 1000)
        except Exception:
            raise blocked(self.page.url) or InboxError("UI_CHANGED", "YouTube Studio does not show this comment.", 3) from None
        await one(comment, "the comment")
        await (await one(comment.locator("ytcp-comment-action-buttons #reply-button button"), "the Reply button")).click()
        composer = comment.locator("ytcp-commentbox[is-reply]")
        editor = composer.locator("textarea")
        try:
            await editor.first.wait_for(state="visible", timeout=self.timeout * 1000)
        except Exception:
            raise InboxError("CANNOT_REPLY", "This comment has no reply field.", 3) from None
        await one(editor, "the reply field")
        if (await editor.input_value()).strip():
            raise InboxError("DRAFT_PRESENT", "The reply field already holds a text; send or delete it in YouTube Studio first.", 3)
        # The Tab key leaves the field, and Studio removes what surrounds the text.
        text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ").strip()
        try:
            await human.enter_message(self.page, editor, text)
            await self.page.wait_for_timeout(500)
            if (await editor.input_value()).strip() != text:
                raise InboxError("TEXT_MISMATCH", "The reply field does not hold the requested text.", 3)
            button = await one(composer.locator("#submit-button button"), "the button that sends the reply")
            if not await button.is_enabled():
                raise InboxError("UI_CHANGED", "YouTube Studio does not let this reply be sent.", 3)
            known = {item["id"] for item in await self.messages(conversation, 100)} if before_send else set()
        except BaseException:
            await self._clear(composer, editor)
            raise
        if before_send is None:
            await self._clear(composer, editor)
            return None
        async with self.page.expect_response(lambda r: called(r.request) == REPLY, timeout=self.timeout * 1000) as answer:
            clicked = int(time.time() * 1000)
            before_send()
            await button.click()
        response = await answer.value
        if response.status >= 400:
            raise InboxError("SEND_REJECTED", f"YouTube answered the reply with status {response.status}; look at the comment.", 4)
        try:
            actions = json.loads(await asyncio.wait_for(response.body(), ANSWER_WITHIN))["actions"]
            raw = next(a["createCommentReplyAction"] for a in actions if "createCommentReplyAction" in a)["contents"]["commentRenderer"]
            if raw["commentId"].startswith(f"{conversation}."):
                item = parse.message(raw, self.me, clicked)
                return {"id": item["id"], "created_at": item["created_at"]}
        except Exception:
            pass
        # Taken, but in an unknown form: the thread itself names the reply. The time in its id is right to within a minute.
        return await accepted_message(self, conversation, text, clicked - 60_000, known)

    async def _clear(self, composer, editor):
        """Leave no text behind. An unsent reply lives only in this page."""
        try:
            await editor.press("ControlOrMeta+A")
            await editor.press("Backspace")
            await composer.locator("#cancel-button button").click(timeout=4000)
        except Exception:
            pass


async def signed_in(context) -> bool:
    """A Google account can hold several channels, so a session alone is not enough: Studio must show the chosen one."""
    for page in context.pages:
        if channel_of(page.url):
            return True
        address = urlparse(page.url)
        if address.netloc == "www.youtube.com" and address.path in {"", "/"}:
            try:
                await page.goto(STUDIO, wait_until="domcontentloaded")
            except PageError:
                pass  # the person is quicker
    return False


NETWORK = Network(id="youtube", title="YouTube", login_url=CHOOSE_CHANNEL, signed_in=signed_in, client=YouTube, port=8803, max_text=10_000)
main = partial(run, NETWORK)
