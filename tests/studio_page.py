"""An invented YouTube Studio: its answers in the shape the real page receives, a fake page and a real HTML page that ask for them."""

import json
import time

ME, OTHER = "UC" + "m" * 22, "UC" + "o" * 22
ASK, REPLY = "/youtubei/v1/comment/get_comments", "/youtubei/v1/comment/create_comment_reply"
DIGITS = "-0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ_abcdefghijklmnopqrstuvwxyz"
SECOND, DAY = 1000, 86_400_000
NOW = int(time.time() * 1000)
UNNAMED = "accepted without a name"  # Studio takes this text and answers in a form nobody knows


def comment_id(number):
    return f"Ug{number:020d}AaAB"


def key(at, extra=0):
    """Eleven characters that begin with a time, as the ids of replies hold them."""
    value, found = (at - 194_357_134_000 << 23) + extra, ""
    for _ in range(11):
        value, digit = divmod(value, 64)
        found = DIGITS[digit] + found
    return found


def reply_id(parent, parent_at, at, extra=0):
    return f"{parent}.{key(parent_at)}{key(at, extra)}"


def ago(at):
    """As Studio says it: whole units, rounded down."""
    passed = max(0, int(time.time() * 1000) - at) // 1000
    for name, length in (("year", 31_557_600), ("month", 2_629_800), ("week", 604_800), ("day", 86_400), ("hour", 3600), ("minute", 60), ("second", 1)):
        if passed >= length or name == "second":
            count = passed // length
            return f"{count} {name}{'' if count == 1 else 's'} ago"


def raw(name, at, by="@ann", text="hi", **extra):
    owner = by == ME
    return {"commentId": name, "authorText": {"simpleText": "@max" if owner else by}, "authorIsChannelOwner": owner,
            "authorEndpoint": {"urlEndpoint": {"url": f"http://www.youtube.com/{'@max' if owner else by}"}},
            "contentText": {"runs": [{"text": text}]}, "publishedTimeText": {"runs": [{"text": ago(at)}]},
            # The moment of the answer, not of the comment: it must never be taken for a time.
            "actionButtons": {"commentActionButtonsRenderer": {"protoCreationMs": str(time.time_ns() // 1_000_000)}},
            "replyCreateEndpoint": {"createCommentReplyEndpoint": {}}, "videoThumbnail": {"commentVideoThumbnailRenderer": {"title": {"simpleText": "Key West"}}}, **extra}


class Studio:
    """Comments of one channel. Threads are {"comment": raw, "replies": [raw, oldest first]}, the newest comment first."""

    def __init__(self, threads, page=30, first_replies=100):
        self.threads, self.page, self.first_replies = {t["comment"]["commentId"]: t for t in threads}, page, first_replies
        self.follow_up, self.asked, self.sent, self.lost = [], [], [], False

    def answer(self, path, body):
        body = json.loads(body)
        assert body["context"]["client"]["clientName"] == 62
        if path == REPLY:
            return self._reply(body)
        self.asked.append(body)
        if "continuation" in body:
            assert set(body) == {"context", "continuation"}
            kind, name, start = body["continuation"].split(":")
            if kind == "list":
                return {"continuationContents": {"itemSectionContinuation": self._list(list(self.threads), int(start))}}
            return {"continuationContents": {"commentRepliesContinuation": self._replies(self.threads[name], int(start), 40)}}
        only = body["commentsFilter"]
        if "commentIdIn" in only:
            names = [n for n in only["commentIdIn"]["values"] if n in self.threads]
        elif "commentCategoryIn" in only:
            names = self.follow_up
        else:
            names = list(self.threads)
        return {"contents": {"itemSectionRenderer": self._list(names, 0)}}

    def _list(self, names, start):
        items = [{"commentThreadRenderer": {"comment": {"commentRenderer": self.threads[n]["comment"]}} | (
            {"replies": {"commentRepliesRenderer": self._replies(self.threads[n], 0, self.first_replies)}} if self.threads[n]["replies"] else {})}
            for n in names[start:start + self.page]]
        ahead = [{"nextContinuationData": {"continuation": f"list::{start + self.page}"}}] if start + self.page < len(names) else []
        return {"contents": [{"messageRenderer": {}}, *items], "continuations": ahead}

    @staticmethod
    def _replies(thread, start, size):
        found = [{"commentRenderer": r} for r in thread["replies"]]
        ahead = [{"nextContinuationData": {"continuation": f"replies:{thread['comment']['commentId']}:{start + size}"}}] if start + size < len(found) else []
        # The newest replies come twice: in the list and as a teaser under the closed thread.
        return {"contents": found[start:start + size], "teaserContents": found[-2:] if start == 0 else [], "continuations": ahead}

    def _reply(self, body):
        name, text, at = body["parent"], body["commentText"], int(time.time() * 1000)
        self.sent.append(text)
        reply = raw(reply_id(name, at - DAY, at, len(self.sent)), at, ME, text)
        if self.lost:
            return {"actions": []}
        self.threads[name]["replies"].append(reply)
        if text == UNNAMED:
            return {"actions": [{"openDialogAction": {}}]}
        return {"actions": [{"createCommentReplyAction": {"parentCommentId": name, "contents": {"commentRenderer": reply}}}]}


def thread(number, at, *replies, **extra):
    """Replies are (when, who, text)."""
    name = comment_id(number)
    return {"comment": raw(name, at, **{"text": f"comment {number}"} | extra), "replies": [raw(reply_id(name, at, when, n), when, who, text) for n, (when, who, text) in enumerate(replies)]}


class Request:
    method = "POST"

    def __init__(self, page):
        self.url = "https://studio.youtube.com" + ASK + "?alt=json"
        self.post_data = json.dumps({"context": {"client": {"clientName": 62, "hl": "ru"}}})
        self.headers = {"authorization": f"SAPISIDHASH {page.signed}", "content-type": "application/json", "x-origin": "https://studio.youtube.com", "cookie": "secret"}

    async def all_headers(self):
        return self.headers


class Response:
    status = 200

    def __init__(self, page):
        self.request = Request(page)


class Page:
    """Asks for comments with a new signature each time it opens."""

    def __init__(self, studio, url=f"https://studio.youtube.com/channel/{ME}"):
        self.studio, self.lands, self.url, self.signed, self.good, self.status, self.sent_headers, self.silent = studio, url, "about:blank", 0, None, 200, None, False

    def on(self, _, listener):
        self.listener = listener

    async def goto(self, url, **_):
        self.url = self.lands if self.lands != f"https://studio.youtube.com/channel/{ME}" or url == "https://studio.youtube.com" else url
        if url.endswith("/comments/inbox") and not self.silent:
            self.signed += 1
            self.listener(Response(self))

    async def evaluate(self, script, argument=None):
        if argument is None:
            return "Max's channel"
        url, self.sent_headers, body, _ = argument
        if self.good is not None and self.sent_headers["authorization"] != f"SAPISIDHASH {self.good}":
            return [401, "{}"]
        return [self.status, json.dumps(self.studio.answer(url.partition(".com")[2].partition("?")[0], body)) if self.status == 200 else "<html>"]


class Context:
    def __init__(self, page):
        self.pages = [page]


# Studio's elements with their names, without their looks. The page signs its own request and enables Reply once there is a text.
HTML = """<!doctype html><title>Channel comments</title>
<ytcp-navigation-drawer><div id="entity-name"> Max's channel </div></ytcp-navigation-drawer><main></main>
<script>
const context = {client: {clientName: 62, hl: 'ru'}};
const ask = (path, body) => fetch(path + '?alt=json', {method: 'POST', body: JSON.stringify({context, ...body}),
  headers: {'content-type': 'application/json', authorization: 'SAPISIDHASH 1_page', 'x-origin': location.origin}});
if (location.pathname === '/') location.replace('/channel/__ME__');
else if (location.pathname.endsWith('/comments/inbox')) {
  const filter = JSON.parse(new URLSearchParams(location.search).get('filter') || '[]')[0];
  const only = filter ? {commentIdIn: {values: filter.value.ids}} : {};
  ask('__ASK__', {commentsFilter: only}).then(r => r.json()).then(answer => {
    for (const item of answer.contents.itemSectionRenderer.contents) if (item.commentThreadRenderer) show(item.commentThreadRenderer.comment.commentRenderer);
  });
}
function show(raw) {
  const row = document.createElement('ytcp-comment-thread');
  row.innerHTML = '<ytcp-comment id="comment"><p></p><ytcp-comment-action-buttons><ytcp-button id="reply-button"><button>Reply</button></ytcp-button></ytcp-comment-action-buttons><div></div></ytcp-comment>';
  const comment = row.firstChild, place = comment.lastChild;
  comment.setAttribute('comment-id', raw.commentId);
  comment.querySelector('p').textContent = raw.contentText.runs[0].text;
  comment.querySelector('#reply-button button').onclick = () => {
    if (raw.nofield) return;
    place.innerHTML = '<ytcp-commentbox is-reply><textarea maxlength="10000"></textarea><ytcp-button id="cancel-button"><button>Cancel</button></ytcp-button><ytcp-button id="submit-button"><button disabled>Reply</button></ytcp-button></ytcp-commentbox>';
    const field = place.querySelector('textarea'), submit = place.querySelector('#submit-button button');
    if (raw.draft) field.value = 'unsent';
    const send = () => ask('__REPLY__', {parent: raw.commentId, commentText: field.value.trim()}).then(() => place.innerHTML = '');
    field.oninput = () => submit.disabled = !field.value.trim();
    field.onkeydown = e => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) send(); };
    submit.onclick = send;
    place.querySelector('#cancel-button button').onclick = () => { document.body.dataset.cancelled = +(document.body.dataset.cancelled || 0) + 1; place.innerHTML = ''; };
  };
  document.querySelector('main').append(row);
}
</script>""".replace("__ME__", ME).replace("__ASK__", ASK).replace("__REPLY__", REPLY)
