---
title: "JSON APIs"
description: "List and mutation endpoints, error conventions, CSRF, webhooks, fetching user-supplied URLs, file uploads, and MCP tools for agents"
---

`uv run stk new <module>` writes a complete, working set of these endpoints in `myapp/<module>/views.py`. Start from that file; this page explains its conventions. For an app with its own frontend, start at [Build a JSON API app](/json-api).

## List endpoints

Lists paginate manually and serialize with the standard library's `json`, so `to_dict()` returns datetimes as `.isoformat()` strings. The response shape is `{items, total, perPage}`, which is what the frontend's [server-paginated table](/frontend#server-paginated-table) expects.

```python
import json

from quart import Response, g, request
from sqlalchemy import func, or_, select
from stk.utils.listing import sort_by

PER_PAGE = 25


@bp.get("/api/posts")
async def list_posts():
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", PER_PAGE, type=int)

    query = select(Post)
    if search := request.args.get("search"):
        query = query.where(
            or_(Post.title.ilike(f"%{search}%"), Post.content.ilike(f"%{search}%"))
        )

    total = await g.db_session.scalar(
        select(func.count()).select_from(query.subquery())
    )
    query = sort_by(query, {"title": Post.title, "created_at": Post.created_at}, Post.id)
    result = await g.db_session.execute(
        query.offset((page - 1) * per_page).limit(per_page)
    )
    items = [p.to_dict() for p in result.scalars().all()]
    return Response(
        json.dumps({"items": items, "total": total, "perPage": per_page}),
        content_type="application/json",
    )
```

Count from `query.subquery()` so filters apply to the total too.

`sort_by` orders by `?sort=title`, or `?sort=-title` for descending, among the columns you list; any other name gives the default order. The last argument is that default. It must be unique, because it also breaks ties: a paged list without a fixed order can repeat a row on the next page and skip another.

## Mutations

The frontend sends `{item: {...}}`. Create is `POST /api/post/`, update is `POST /api/post/<id>` (POST, not PUT), delete is `DELETE /api/post/<id>`. Admin mutations are logged with `Activity.register`.

```python
@bp.post("/api/post/")
async def create_post():
    data = (await request.json).get("item", {})
    if not data.get("title"):
        return {"message": "Title is required"}, 400
    post = await Post().from_dict(data)
    g.db_session.add(post)
    try:
        await g.db_session.flush()  # assigns post.id for the audit entry
        await Activity.register(current_user.id, "Post Create", post.to_dict())
        await g.db_session.commit()
        return {"message": "Post created"}
    except Exception:
        await g.db_session.rollback()
        log.exception("Error creating post")
        return {"message": "Error creating post"}, 412
```

Under `/api/`, stk checks the body of every POST, PUT, and PATCH before your handler runs: a JSON body must be an object, and its `item`, if present, an object too. Multipart uploads and requests without a body pass through once the CSRF check has. Any other body gets a 400. `await request.json` in such a handler never returns `None`: a request without a JSON body is answered with a 400 there. `get_json(silent=True)` still returns `None`.

Responses are `{"message": ...}`: 400 for invalid input, 404 for a missing row, 412 for a failed write. An unhandled exception reaches stk's global error handler (`stk/app.py`), which rolls back the session and returns JSON for API requests.

## Protecting endpoints

Put auth on the blueprint so no route can forget it:

```python
@bp.before_request
@auth_required("session")
@roles_required("admin")
async def before_request():
    pass
```

`uv run stk inspect routes --json` reports which routes are guarded, and `stk verify` fails if a route reported as guarded is reachable anonymously. A blueprint with a hand-written `before_request` is reported as `"required": null, "scheme": "unknown"`: stk cannot tell whether that hook checks the user, so read it, or use `@auth_required("session")`.

## Rows that belong to a user

`stk new` writes admin-only pages over every row. When each row belongs to the signed-in user, give the model `user_id = Column(Integer, ForeignKey("user.id"), nullable=False, index=True)`, guard the blueprint with `@auth_required("session")` alone, and put the owner in every query:

```python
async def own_note(note_id):
    return await g.db_session.scalar(
        select(Note).where(Note.id == note_id, Note.user_id == current_user.id)
    )


@bp.post("/api/note/<int:note_id>")
async def update_note(note_id):
    note = await own_note(note_id)
    if note is None:
        return {"message": "Note not found"}, 404
    ...
```

Another user's row answers 404, the same as a row that does not exist. Lists filter on `Note.user_id == current_user.id`, and create sets `note.user_id = current_user.id` after `from_dict`: the owner comes from the session, never from the request body.

## CSRF and webhooks

Every mutation requires a CSRF token, which Axios sends from the shared layout token. A third-party webhook without a session opts out with `@csrf_exempt` from `stk.security`, placed under the route decorator, and must authenticate the caller itself, for example by checking an HMAC signature. See [Authentication](/authentication). To sign users in over JSON, copy the [sign-in routes](/json-api#sign-in-routes).

## Fetching user-supplied URLs

Never pass a URL a user or client typed to `httpx2` directly: it can point at `localhost`, the database host, or the cloud metadata service at `169.254.169.254`. Use `fetch` from `stk.utils.netguard`:

```python
import httpx2

from stk.utils.netguard import Blocked, fetch


@bp.post("/api/preview")
async def preview():
    url = (await request.json).get("item", {}).get("url", "")
    try:
        response, final_url = await fetch(url, timeout=5, max_bytes=500_000)
    except Blocked as exc:
        return {"message": str(exc)}, 400
    except (TimeoutError, httpx2.HTTPError):
        return {"message": "URL could not be fetched"}, 412
    return {"status": response.status_code, "url": final_url}
```

`fetch` sends a GET and returns the response with its body read, plus the URL after redirects. It resolves the host once, refuses it unless every address is public, and connects to that exact address while TLS still verifies the hostname, so DNS rebinding cannot swap in an internal address after the check. Every redirect hop is checked the same way, and `Authorization` and `Cookie` headers are dropped once a redirect leaves the original host.

It raises `Blocked` for anything other than `http` or `https`, credentials in the URL, decimal, octal or hex IP literals (`2130706433`, `0x7f.1`), loopback, private, link-local, CGNAT, multicast, reserved and unspecified addresses (IPv4 and IPv6, including IPv4-mapped and NAT64 forms), more than `max_redirects` redirects (default 5), and a body over `max_bytes` after decompression (default 1 MiB). `timeout` (default 10 seconds) bounds the whole fetch and raises `TimeoutError`. Environment proxies are ignored, since a proxy would resolve the name itself. Cookies are never carried from one hop to the next. In tests, pass `transport=httpx2.MockTransport(handler)` and patch `stk.utils.netguard.resolve` (an async `(host, port) -> list of addresses`) to fake DNS.

For a large download, `stream` takes the same arguments plus `follow_redirects` and yields the response with its body unread:

```python
from stk.utils.netguard import stream

async with stream(url, timeout=60, max_bytes=50_000_000) as (response, final_url):
    async for chunk in response.aiter_bytes():
        out.write(chunk)
```

`timeout` covers reading the body inside the block too. `max_bytes` (no cap by default) makes any read raise `Blocked` once more decoded bytes than that arrive. With `follow_redirects=False` a redirect is yielded as is instead of followed.

`pin(url)` runs the same checks without fetching and returns `(url with the checked IP, Host header, TLS server name)`. Use it to vet a URL that another client, such as a headless browser, is about to open. When a host has both IPv4 and IPv6 addresses, all of them must be public and the connection goes to an IPv4 one, because a host without an IPv6 route (a default Docker network) still resolves AAAA records.

## File uploads

`stk.files` is opt-in: add it to the app's extensions, `Stk(__name__, config=Config, extensions=[stk.files, ...])` with `import stk.files`. Its table, `stk_file`, comes with `uv run stk db upgrade` either way.

| Route | Does |
|---|---|
| `POST /files/` | Multipart upload of one field named `file`, login required. Returns `{"item": {id, filename, size, content_type, sha256, url, thumb_url, user_id, created_at}}`. |
| `GET /files/<id>` | The bytes, if `app.file_access` allows. |
| `GET /files/<id>/thumb` | A WebP no larger than 480px on its long side, for images. |

```js
const form = new FormData();
form.append("file", file);
const { data } = await axios.post("/files/", form);
```

The content type comes from the file's leading bytes, never from the client: PNG, JPEG, GIF, WebP, and PDF are recognized, anything else is refused with 415, and a file over `STK_UPLOAD_MAX_BYTES` with 413. Send the CSRF token in the `X-CSRFToken` header (Axios does); a token inside the form makes the body parse under Quart's `MAX_CONTENT_LENGTH` instead of the upload limit. An image is decoded once at upload to make its thumbnail, so bytes that only look like an image are refused with 400. The same user uploading the same bytes again gets the existing row back.

Downloads send `X-Content-Type-Options: nosniff`, a sandboxing `Content-Security-Policy`, and `Cache-Control: private, no-store`. Images display inline; every other type downloads as an attachment under its original name. A file the user may not read answers 404, so ids reveal nothing.

By default only the uploader and admins may read a file. Replace the check after building the app with an async function of the user and the `File` row:

```python
from stk.files.views import can_read


async def file_access(user, file):
    return await can_read(user, file) or await is_shared_with(user, file)


app.file_access = file_access
```

Bytes are content-addressed on local disk at `<STK_UPLOAD_DIR>/<sha[:2]>/<sha>`, written to a temp file and renamed, so equal bytes are stored once and a crash never leaves half a file. `stk.files.store` gives tasks and commands the same store: `save(data)` returns the sha256, `open(sha)`, `path(sha)`, `exists(sha)`, `delete(sha)`. Keys must be 64 lowercase hex characters, so no key reaches outside the directory. Rows share bytes, so delete bytes only once no `File` names them. In Docker, point `STK_UPLOAD_DIR` at a mounted volume; the default under `instance/` does not survive a rebuilt container. One machine's disk is the ceiling: move to object storage when a second app server needs the files.

## Agent tools (MCP)

An app can expose its own functions to AI agents. Opt in by adding `stk.mcp` to the app's extensions (`import stk.mcp`, then `extensions=[stk.mcp, ...]`); without it stk registers no `/mcp` and no `/tokens/` page, so an app is free to serve its own MCP endpoint. stk serves the tools at `POST /mcp` as a stateless MCP server: MCP `2026-07-28` with `server/discover`, plus `initialize` and `ping` for clients on `2025-11-25`, `2025-06-18`, and `2025-03-26`. Every reply is one JSON object; there are no sessions and no SSE.

Register a tool with `@tool` from `stk.mcp`, in any module your extension imports:

```python
from quart import g
from quart_security import current_user
from sqlalchemy import select
from stk.mcp import ToolError, tool


@tool(
    "notes.search",
    "Search the caller's notes by title.",
    {
        "type": "object",
        "properties": {"query": {"type": "string", "minLength": 1}},
        "required": ["query"],
        "additionalProperties": False,
    },
    role="editor",
)
async def search_notes(arguments):
    rows = await g.db_session.scalars(
        select(Note).where(
            Note.user_id == current_user.id,
            Note.title.ilike(f"%{arguments['query']}%"),
        )
    )
    notes = [n.to_dict() for n in rows]
    if not notes:
        raise ToolError("No notes match; try a shorter query")
    return {"notes": notes}
```

The tool receives arguments already validated against its JSON Schema, and runs as the token's user: `current_user` and `g.db_session` work as in a handler, so apply the same ownership checks a route would. A returned object becomes `structuredContent` and must be serializable by the standard library's `json` (return datetimes as `.isoformat()` strings); raise `ToolError` for a message the agent can act on. stk commits after the tool returns and rolls back on any error, then logs one `MCP Tool Call` activity naming the tool and token, never the arguments.

Each user creates and revokes tokens at `/tokens/` (Account → Agent Tokens). A token is shown once, stored only as its sha256, and expires after 90 days. A password change, an admin email change or "log out everywhere" revokes every token the user holds. Its scopes are roles the user holds; a tool with `role="editor"` needs a token scoped to `editor` and a user who still holds that role, checked on every call. A tool without a role is open to any valid token. `tools/list` shows each token only the tools it can call.

An agent sends the token as `Authorization: Bearer <token>`. For Claude Code:

```bash
claude mcp add --transport http myapp https://myapp.example.com/mcp --header "Authorization: Bearer stk_mcp_..."
```

The endpoint is exempt from CSRF because a session cookie never authenticates it, refuses a foreign `Origin`, and allows 120 requests per token per minute (`STK_MCP_REQUEST_LIMIT`). There is no OAuth authorization server yet, so clients that only support MCP's OAuth discovery cannot connect; give them a header instead.
