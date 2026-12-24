"""Comments and replies against an invented Studio: reading, times, refusals and the HTTP answers an inbox application relies on."""

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime
import json
from pathlib import Path
import time

from aiohttp.test_utils import TestClient, TestServer
from inbox_automation import InboxError, service as module
from inbox_automation.service import Service, application
from inbox_automation.state import State
import pytest

from studio_page import DAY, ME, NOW, OTHER, SECOND, Context, Page, Studio, comment_id, key, raw, reply_id, thread
from youtube_automation import inbox_parse as parse
from youtube_automation.inbox import NETWORK, YouTube, blocked, channel_of, main, signed_in

TOKEN = "t" * 32
HOUR = DAY // 24
LONG = comment_id(500)


def full():
    """70 comments an hour apart, and an older one with 250 replies a minute apart."""
    many = [(NOW - 90 * DAY + n * 60 * SECOND, ME if n % 2 else "@bob", f"reply {n}") for n in range(250)]
    return [*(thread(n, NOW - n * HOUR - 5 * 60 * SECOND) for n in range(70)), thread(500, NOW - 100 * DAY, *many)]


@pytest.fixture
def page():
    return Page(Studio(full()))


async def opened(page):
    return await YouTube(Context(page), timeout=1).open()


async def code(call):
    with pytest.raises(InboxError) as failure:
        await call
    return failure.value.code


def at(text):
    return datetime.fromisoformat(text).timestamp() * 1000


async def test_identity_and_paging_through_comments(page):
    client = await opened(page)
    assert (client.me, client.handle, client.name) == (ME, "", "Max's channel")
    found = await client.conversations(71)
    assert [c["id"] for c in found] == [comment_id(n) for n in (*range(70), 500)]
    assert found[0]["title"] == "@ann · Key West" and found[0]["group"] and found[0]["can_reply"] and found[0]["unread"] == 0
    assert found[0]["participants"] == [{"id": "@ann", "handle": "ann", "name": "@ann"}]
    assert {p["id"] for p in found[-1]["participants"]} == {"@ann", "@bob"}
    assert len(await client.conversations(5)) == 5
    # Cookies stay with the browser; only what Studio's page adds is repeated, and times are asked for in English.
    assert page.sent_headers == {"authorization": "SAPISIDHASH 1", "content-type": "application/json", "x-origin": "https://studio.youtube.com"}
    assert page.studio.asked[-1]["context"]["client"] == {"clientName": 62, "hl": "en"}


async def test_an_old_comment_with_a_new_reply_comes_first(page):
    old = thread(900, NOW - 400 * DAY, (NOW - 30 * SECOND, "@bob", "late"))
    page.studio.threads[old["comment"]["commentId"]], page.studio.follow_up = old, [old["comment"]["commentId"]]
    found = await (await opened(page)).conversations(3)
    assert found[0]["id"] == comment_id(900) and found[0]["last_message"]["text"] == "late" and len(found) == 3


async def test_a_reply_that_arrives_between_the_two_requests_is_shown(page):
    client = await opened(page)
    ask, first = client._list, comment_id(0)

    async def later(**only):
        if only:
            page.studio.threads[first] = thread(0, NOW - 5 * 60 * SECOND, (NOW - 30 * SECOND, "@bob", "late"))
            page.studio.follow_up = [first]
        return await ask(**only)

    client._list = later
    found = await client.conversations(3)
    assert found[0]["id"] == first and found[0]["last_message"]["text"] == "late"


async def test_replies_page_back_without_gaps_or_repeats(page):
    client = await opened(page)
    seen, before = [], None
    while batch := await client.messages(LONG, 40, before):
        seen, before = seen + batch, batch[-1]["id"]
    assert [m["text"] for m in seen] == [f"reply {n}" for n in reversed(range(250))] + ["comment 500"]
    assert seen[0]["outgoing"] and seen[0]["sender"] == {"id": ME, "handle": "max", "name": "@max"}
    assert not seen[1]["outgoing"] and seen[1]["sender"] == {"id": "@bob", "handle": "bob", "name": "@bob"}


async def test_the_list_and_the_history_name_a_message_the_same_way_every_time(page):
    """Events depend on it, and Studio writes the moment of its answer into every comment."""
    client = await opened(page)
    short = thread(600, NOW - 2 * DAY, (NOW - DAY, "@bob", "one"))
    page.studio.threads = {LONG: page.studio.threads[LONG], comment_id(600): short, comment_id(1): page.studio.threads[comment_id(1)]}
    first = {c["id"]: c["last_message"]["id"] for c in await client.conversations(5)}
    await asyncio.sleep(0.01)
    assert first == {c["id"]: c["last_message"]["id"] for c in await client.conversations(5)}
    for name in (comment_id(600), comment_id(1)):
        assert (await client.messages(name))[0]["id"] == first[name]
    assert first[comment_id(1)] == f"0.{comment_id(1)}"


def test_times():
    sent = NOW - 3 * DAY
    assert abs(parse.moment(key(sent, 5)) - sent) <= 1
    # Two keys of one public reply, as YouTube gave them: a comment and the reply to it.
    comment, reply = parse.moments("UgzAAAAAAAAAAAAAAAA4AaABAg.AejM6Gn-eQ9AenYuAYy2M_")
    assert comment < reply and [datetime.fromtimestamp(m / 1000).year for m in (comment, reply)] == [2026, 2026]
    assert parse.moments(comment_id(1)) is None
    with pytest.raises(InboxError) as failure:
        parse.moments(comment_id(1) + ".short")
    assert failure.value.code == "PAGE_CHANGED"

    def created(name, said, first=None):
        item = parse.message(raw(name, NOW, publishedTimeText={"simpleText": said}), ME, NOW, first)
        return item["created_at"] and at(item["created_at"])

    exact = reply_id(comment_id(1), sent - DAY, sent)
    assert abs(created(exact, "3 days ago") - sent) <= SECOND
    for off in (-40, 40):  # the key is right to within a minute, the words to within a second; the key is kept because it never changes
        recent = reply_id(comment_id(1), sent, NOW - 5 * SECOND + off * SECOND)
        assert abs(created(recent, "5 seconds ago") - (NOW - 5 * SECOND + off * SECOND)) <= SECOND
    assert abs(created(exact, "a while ago") - sent) <= SECOND  # words nobody knows do not hide a known time
    assert abs(created(exact, "11 years ago") - (NOW - 11 * 31_557_600_000)) <= SECOND  # a key that disagrees with the words
    assert abs(created(comment_id(1), "2 months ago (edited)") - (NOW - 2 * 2_629_800_000)) <= SECOND
    assert abs(created(comment_id(1), "4 days ago", sent - DAY) - (sent - DAY)) <= SECOND  # its first reply tells it
    assert created(comment_id(1), "a while ago") is None


def test_message_variants():
    def shown(**extra):
        return parse.message(raw(comment_id(1), NOW, **extra), ME, NOW)

    assert shown(contentText={"runs": [{"text": "a "}, {"text": "b"}]})["text"] == "a b"
    assert shown(publishedTimeText={"runs": [{"text": "2 days ago (edited)"}]})["edited"] and not shown()["edited"]
    assert shown(contentText=None)["attachments"] == [{"kind": "other", "name": None}] and shown()["attachments"] == []
    voice = shown(contentText=None, voiceReplyContainerViewModel={"voiceReplyContainerViewModel": {"transcriptText": "spoken"}})
    assert (voice["text"], voice["attachments"]) == ("spoken", [{"kind": "audio", "name": None}])
    assert shown(commentImageAttachmentRenderer={})["attachments"] == [{"kind": "image", "name": None}]
    nobody = shown(authorText=None, authorEndpoint=None)["sender"]
    assert nobody == {"id": "", "handle": "", "name": "YouTube"}
    closed = thread(1, NOW, replyCreateEndpoint=None)
    assert not parse.can_reply({"comment": {"commentRenderer": closed["comment"]}})


@pytest.mark.parametrize("status, expected", [(429, "RATE_LIMITED"), (400, "YOUTUBE_ERROR"), (500, "YOUTUBE_ERROR")])
async def test_refusals_are_named(page, status, expected):
    client = await opened(page)
    page.status = status
    assert await code(client.conversations()) == expected


async def test_a_refused_signature_is_replaced_once(page):
    client = await opened(page)
    page.good = 2
    assert len(await client.conversations(3)) == 3 and page.signed == 2
    page.good = 99
    assert await code(client.conversations(3)) == "SIGNED_OUT"
    client.signed_at, page.good = time.monotonic() - 3600, None
    signed = page.signed
    await client.messages(LONG, 1)
    assert page.signed == signed + 1  # an old signature is not tried at all


async def test_a_page_that_says_nothing(page):
    page.silent = True
    assert await code(opened(page)) == "PAGE_CHANGED"


@pytest.mark.parametrize("value", ["", "x", "a/b/c/d/e/f/g", 'Ug"]}}]&x=12345678', None, "Ug" * 60])
async def test_a_conversation_id_cannot_change_the_request(page, value):
    client = await opened(page)
    asked = len(page.studio.asked)
    assert await code(client.messages(value)) == "INVALID_CONVERSATION" and len(page.studio.asked) == asked


async def test_an_unknown_comment_and_one_without_replies(page):
    client = await opened(page)
    assert await code(client.messages(comment_id(999))) == "CONVERSATION_NOT_FOUND"
    page.studio.threads[comment_id(1)]["comment"]["replyCreateEndpoint"] = None
    assert await code(client.send(comment_id(1), "hello", lambda: None)) == "CANNOT_REPLY" and page.studio.sent == []


async def test_pages_that_need_the_owner(page):
    studio = f"https://studio.youtube.com/channel/{ME}"
    assert channel_of(studio) == channel_of(studio + "/comments/inbox?filter=x") == ME
    for other in ("https://studio.youtube.com/", f"https://www.youtube.com/channel/{ME}", f"https://studio.youtube.com.evil.example/channel/{ME}"):
        assert channel_of(other) is None
    assert blocked(studio) is None
    assert blocked("https://accounts.google.com/v3/signin/identifier").code == "SIGNED_OUT"
    assert blocked("https://accounts.google.com/v3/signin/challenge/pwd").code == "CHALLENGE"
    assert blocked("https://www.youtube.com/oops").code == "CHALLENGE"


async def test_signing_in_ends_at_the_channel_the_owner_chose(page):
    context = Context(page)
    page.url = "https://www.youtube.com/channel_switcher?next=x"
    assert not await signed_in(context) and page.url.endswith("next=x")
    page.url, page.lands = "https://www.youtube.com/", f"https://studio.youtube.com/channel/{OTHER}"
    assert not await signed_in(context)  # the front page goes on to Studio
    assert await signed_in(context) and channel_of(page.url) == OTHER


@pytest.fixture
async def api(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "LOOK_EVERY", 0.01)
    monkeypatch.setattr("youtube_automation.inbox.LOOK_AGAIN", 0.02)
    page = Page(Studio([thread(1, NOW - DAY)]), f"https://studio.youtube.com/channel/{ME}")

    @asynccontextmanager
    async def session(profile, headless=True):
        page.url = page.lands
        yield Context(page)

    service = Service(NETWORK, State(tmp_path / "state"), session)
    async with TestClient(TestServer(application(service, TOKEN)), headers={"Authorization": f"Bearer {TOKEN}"}) as client:
        client.page = page
        yield client


async def ready(api):
    async with asyncio.timeout(5):
        while True:
            accounts = (await (await api.get("/accounts")).json())["accounts"]
            if accounts and accounts[0]["status"] not in {"signing_in", "starting"}:
                return accounts[0]
            await asyncio.sleep(0.01)


async def test_the_service_signs_in_reads_and_reports_new_comments(api):
    assert (await (await api.post("/accounts")).json())["account"] == "youtube-1"
    assert await ready(api) == {"account": "youtube-1", "name": "Max's channel", "handle": "", "status": "ready", "error": None}
    path = "/accounts/youtube-1/conversations"
    assert (await (await api.get(path)).json())["conversations"][0]["id"] == comment_id(1)
    assert len((await (await api.get(f"{path}/{comment_id(1)}/messages?limit=5")).json())["messages"]) == 1
    cursor = (await (await api.get("/events")).json())["cursor"]
    await asyncio.sleep(0.2)  # several looks at the same comments are not news
    assert (await (await api.get("/events", params={"after": cursor, "wait": 0})).json())["events"] == []
    studio = api.page.studio
    studio.threads = {t["comment"]["commentId"]: t for t in (
        thread(2, NOW, text="a new comment"), thread(1, NOW - DAY, (NOW - 2 * SECOND, "@bob", "one"), (NOW - SECOND, "@ann", "two")))}
    found = []
    async with asyncio.timeout(5):
        while len(found) < 3:
            news = await (await api.get("/events", params={"after": cursor, "wait": 5})).json()
            found, cursor = found + news["events"], news["cursor"]
    assert sorted(e["message"]["text"] for e in found) == ["a new comment", "one", "two"]
    assert [e["message"]["text"] for e in found if e["conversation"] == comment_id(1)] == ["one", "two"]
    api.page.url = "https://accounts.google.com/v3/signin/identifier"
    async with asyncio.timeout(5):
        while (await ready(api))["status"] == "ready":
            await asyncio.sleep(0.01)
    assert (await ready(api))["status"] == "signed_out"


def test_the_command_and_its_settings(capsys, tmp_path, monkeypatch):
    assert main(["--state-dir", str(tmp_path / "state"), "accounts"]) == 0
    assert json.loads(capsys.readouterr().out) == {"platform": "youtube", "schema": 1, "status": "ok", "error": None, "accounts": []}
    assert main(["--version"]) == 0
    assert json.loads(capsys.readouterr().out)["version"] == NETWORK.version != "0"
    monkeypatch.setenv("YOUTUBE_AUTOMATION_STATE_DIR", str(tmp_path))
    assert NETWORK.version == (Path(__file__).parents[1] / "VERSION").read_text().strip()
    assert (NETWORK.state_root(), NETWORK.setting("TOKEN"), NETWORK.max_text, NETWORK.port) == (tmp_path, "YOUTUBE_AUTOMATION_TOKEN", 10_000, 8803)
