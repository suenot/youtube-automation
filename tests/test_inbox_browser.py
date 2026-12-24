"""Studio's requests and its reply field in the real browser, against an invented page. Nothing leaves this computer.

Run with YOUTUBE_AUTOMATION_BROWSER_TESTS=1.
"""

import asyncio
from functools import partial
import os
from urllib.parse import urlparse

from inbox_automation import InboxError
from inbox_automation.browser import browser_session
import pytest

from studio_page import DAY, HTML, ME, NOW, REPLY, UNNAMED, Studio, comment_id, thread
from youtube_automation import inbox
from youtube_automation.inbox import YouTube

pytestmark = pytest.mark.skipif(not os.environ.get("YOUTUBE_AUTOMATION_BROWSER_TESTS"), reason="needs the browser")
TEXT = "Спасибо!\n\nsecond line \U0001f334"


async def test_read_and_reply_in_the_real_browser(tmp_path, monkeypatch):
    studio, signed = Studio([thread(1, NOW - DAY, text="hello"), thread(2, NOW - DAY, draft=True), thread(3, NOW - DAY, nofield=True)]), []

    async def answer(route):
        request, path = route.request, urlparse(route.request.url).path
        if path.startswith("/youtubei/"):
            signed.append((path, (request.headers.get("authorization"), request.headers.get("x-origin"))))
            await route.fulfill(json=studio.answer(path, request.post_data))
        else:
            await route.fulfill(content_type="text/html", body=HTML)

    (tmp_path / "profile").mkdir()
    async with browser_session(tmp_path / "profile") as context:
        await context.route("**/*", answer)
        client = await YouTube(context, timeout=60).open()
        assert (client.me, client.name) == (ME, "Max's channel")
        assert [c["last_message"]["text"] for c in await client.conversations()] == ["hello", "comment 2", "comment 3"]
        # A rehearsal types, reads the text back, clears it and sends nothing.
        assert await client.send(comment_id(1), TEXT, None) is None and studio.sent == []
        assert await client.page.evaluate("document.body.dataset.cancelled") == "1" and await client.page.locator("ytcp-commentbox").count() == 0
        boundary = []
        sent = await client.send(comment_id(1), TEXT, lambda: boundary.append(len(studio.sent)))
        assert boundary == [0] and studio.sent == [TEXT]
        shown = (await client.messages(comment_id(1)))[0]
        assert sent == {"id": shown["id"], "created_at": shown["created_at"]} and shown["outgoing"] and shown["text"] == TEXT
        # Studio answers in an unknown form: the comment itself names the reply.
        sent = await client.send(comment_id(1), UNNAMED, lambda: None)
        assert sent["id"] == (await client.messages(comment_id(1)))[0]["id"] and studio.sent == [TEXT, UNNAMED]
        # The answer names nothing and the comment shows nothing new: the same words sent a moment ago are not this reply.
        studio.lost = True
        monkeypatch.setattr(inbox, "accepted_message", partial(inbox.accepted_message, within=0.1))
        with pytest.raises(InboxError) as failure:
            await asyncio.wait_for(client.send(comment_id(1), UNNAMED, lambda: None), 45)
        assert (failure.value.code, failure.value.exit_code) == ("SUBMISSION_UNCERTAIN", 4) and len(studio.sent) == 3
        for number, expected in ((2, "DRAFT_PRESENT"), (3, "CANNOT_REPLY")):
            client.timeout = 3
            with pytest.raises(InboxError) as failure:
                await client.send(comment_id(number), "x", None)
            assert failure.value.code == expected
        # Only the page itself sends replies; reading repeats the page's signature.
        assert [path for path, _ in signed].count(REPLY) == 3
        assert {mark for _, mark in signed} == {("SAPISIDHASH 1_page", "https://studio.youtube.com")}
