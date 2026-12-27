# youtube-automation

Read the comments under your own YouTube videos and reply to them, and publish videos, from your own channel: from the command line, or through a small local HTTP API.
It drives YouTube Studio itself in [Camoufox](https://github.com/daijro/camoufox), so it needs no API key.

| Part | What it does |
|---|---|
| `youtube-automation` | Comments: list threads, read, reply, and a local HTTP service with new-comment events |
| [`youtube-automation-prepare`](https://github.com/suenot/youtube-automation-prepare) | Uploads a prepared video with its metadata through YouTube Studio |
| [`youtube-automation-metadata`](https://github.com/suenot/youtube-automation-metadata) | Prepares titles, descriptions, tags, chapters and subtitles |

> **Know the risk.** The rules of YouTube restrict automated access. Google may ask for a verification, limit the account or suspend it. Use this only for your own channel and at a human pace. It is not a tool for mass commenting: a channel sends at most 40 replies a day unless you change that.

## Install

Needs Python 3.12 or 3.13 and [uv](https://docs.astral.sh/uv/getting-started/installation/). macOS or Linux; on Linux also install the system package `xvfb`, because a browser without a window runs on a virtual display there.

```sh
git clone https://github.com/suenot/youtube-automation
cd youtube-automation
uv sync --locked
uv run --locked python -m camoufox fetch
uv run --locked youtube-automation --version
```

Dependencies are pinned in `pyproject.toml` and `uv.lock`: Camoufox 0.5.7 with its paired browser `official/156.0.1-beta.34`, Playwright 1.60.0 and [inbox-automation](https://github.com/suenot/inbox-automation) 0.3.4. An optional `CAMOUFOX_EXECUTABLE_PATH` must identify that paired browser with matching `version.json`.

## Comments

**Everything you send is a public reply.** Anyone can read it under the video.

A comment with its replies is one conversation; its id is the id of the comment. The title is the author and the video.

### Sign in

```sh
uv run youtube-automation login --account main
```

A browser window opens. Sign in to Google there and choose the channel; the window closes by itself when that channel's Studio opens. The password goes only to Google's page. One account here is one channel: add another account for another channel.

### Command line

Every command prints one line of JSON to stdout; diagnostics go to stderr.

```sh
uv run youtube-automation accounts
uv run youtube-automation conversations --account main --limit 20
uv run youtube-automation messages --account main --conversation COMMENT_ID --limit 20
uv run youtube-automation send --account main --conversation COMMENT_ID --request-id thanks-1 --text "Thank you!"
uv run youtube-automation status --account main --request-id thanks-1
uv run youtube-automation logout --account main
```

| Exit code | Meaning |
|---|---|
| 0 | Done |
| 2 | Wrong input, or a sign-in is needed |
| 3 | Failed before anything was sent |
| 4 | The click on Reply happened, but YouTube did not confirm it or the result could not be saved. Look at the comment; the same request is never sent again |

`messages --before MESSAGE_ID` reads the messages before that one.

A `--request-id` names one reply. Once the reply has left, repeating the command returns the first result and does not send twice; a request that failed before that (exit code 3) is tried again. `send --dry-run` types the reply, checks it, cancels it and does not click Reply.

### Local service

```sh
export YOUTUBE_AUTOMATION_TOKEN="$(openssl rand -hex 24)"
uv run youtube-automation serve --port 8803
```

The service keeps one headless browser open per account and listens on 127.0.0.1 only. Every request needs `Authorization: Bearer <token>`.

| Request | Answer |
|---|---|
| `GET /health` | `{status, version, core}` |
| `GET /accounts` | `{accounts: [{account, name, handle, status, error}]}`; status is `signing_in`, `starting`, `ready`, `signed_out` or `error` |
| `POST /accounts` | Opens a sign-in window for a new account: `202 {account, status}` |
| `POST /accounts/{account}/login` | Opens a sign-in window for an account that was signed out |
| `DELETE /accounts/{account}` | Deletes the session from this computer |
| `GET /accounts/{account}/conversations?limit=20` | `{conversations: [...]}`, latest first |
| `GET /accounts/{account}/conversations/{id}/messages?limit=20&before=MESSAGE_ID` | `{messages: [...]}`, newest first |
| `POST /accounts/{account}/conversations/{id}/messages` | Publishes a reply. Body `{text, request_id}`; answers `{status, message, error}` |
| `GET /events?after=CURSOR&wait=25` | Waits for new comments: `{events: [{account, conversation, message}], cursor, reset}`. `reset: true` means events may have been missed, so read the conversations again |

Errors are `{error: {code, message}}`. Studio does not update its list by itself, so the service asks for the comments every three minutes.

[linkedin-automation](https://github.com/suenot/linkedin-automation), [x-automation](https://github.com/suenot/x-automation) and [threads-automation](https://github.com/suenot/threads-automation) serve the same API for the direct messages of their networks.

### Settings

| Variable | Default | |
|---|---|---|
| `YOUTUBE_AUTOMATION_STATE_DIR` | `~/.local/state/youtube-automation` | Browser profiles and the send journal, readable only by you |
| `YOUTUBE_AUTOMATION_DAILY_SENDS` | `40` | Replies an account may send in 24 hours |
| `YOUTUBE_AUTOMATION_TOKEN` | | Secret for `serve` |

The journal keeps a digest of each reply, not its text.

### Limits

Checked on the live site with a saved session: finding out which channel is signed in, listing comments, reading one, and the reply field up to the click. That channel had one comment and no replies. Replies, long lists and sending were so far checked only in the real browser against an invented page built like Studio's. The sign-in window was not tried with a channel yet.

What was not checked live still needs people with real accounts: [testers wanted](https://github.com/suenot/youtube-automation/issues/5).

- **Times are not exact.** Studio says only "2 months ago". A reply's time is read from its id, where YouTube keeps it undocumented, and is right to within a minute. A comment nobody has answered has only Studio's words, so its time is approximate.
- Only published comments are listed, not those held for review.
- A reply by someone else to an old comment can be missed when you never answered in that thread: Studio lists comments by the time of the comment, not of its last reply.
- Studio keeps no read marks for comments, so `unread` is always 0.
- A reply is text of up to 10000 characters; a tab becomes a space. A long reply takes minutes, because it is typed key by key.

## Publishing

The two publishing tools are Git submodules with their own commands and dependencies; this repository pins revisions that work together.

```sh
git submodule update --init --recursive
```

### Caribbean Awesome publication

The first Short is [publicly listed on the channel](https://www.youtube.com/@caribbeanawesome/shorts) at [wZqnYESB3Us](https://www.youtube.com/shorts/wZqnYESB3Us). The verified channel ID is `UCa5ng53XBSQ6Z-kZ0u4uFdQ`, display name **Caribbean Awesome**. The publisher imported the authorized Firefox session into its own persistent Camoufox profile and passed a read-only preflight against this exact Short: channel, saved title, description and Public visibility matched. It did not attach a file or press Save/Publish. The publisher's `--request-id` journal and `--require-public` guard support repeatable future calls; use explicit `--visibility public` for this campaign. See [publisher instructions](youtube-automation-prepare/README.md) for the command and recovery rules.

If the saved session expires, refresh it with the publisher's
`login.py --refresh --firefox-profile '/path/to/profile' --channel-handle @caribbeanawesome`.
Refresh keeps the existing channel binding and request journal, verifies the
same channel, and restores previous cookies if verification fails. This repair
is covered by 14 focused login/channel checks. On 2026-10-08, live refresh verified
the saved channel and the CLI published the [Key West Short](https://www.youtube.com/shorts/F4gRxvE5MX0)
with matching saved metadata and Public visibility. A cookie-free Camoufox session
confirmed its exact title, channel and 41.721-second playback.

## Development

```sh
uv run --locked pytest
YOUTUBE_AUTOMATION_BROWSER_TESTS=1 uv run --locked pytest tests/test_inbox_browser.py
```

The browser test opens an invented Studio page in the real browser; nothing leaves the computer. The version is in `pyproject.toml` and `VERSION`; changes are in `CHANGELOG.md`.
