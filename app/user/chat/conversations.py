import os

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from app.ai.memory.conversation_store import ConversationStore
from app.user.chat.share_page import render_not_found, render_share_page
from app.server.security.dependencies import current_user_id

router = APIRouter(tags=["conversations"])
_store = ConversationStore()


class ConversationSummary(BaseModel):
    conversation_id: str
    status: str
    created_at: str
    updated_at: str
    closed_at: str | None = None
    title: str = ""
    message_count: int = 0
    updated_ms: int = 0


class ConversationListResponse(BaseModel):
    conversations: list[ConversationSummary]


class ConversationMessage(BaseModel):
    role: str
    content: str
    sources: list[dict[str, str]] = []


class ConversationDetail(BaseModel):
    id: str
    title: str = ""
    messages: list[ConversationMessage] = []


class TruncateRequest(BaseModel):
    keep: int = 0


class RenameThreadRequest(BaseModel):
    title: str


class ShareLinkResponse(BaseModel):
    share_url: str


class SharedMessage(BaseModel):
    role: str
    text: str


class SharedThreadResponse(BaseModel):
    messages: list[SharedMessage]
    title: str = ""


class ConversationActionResponse(BaseModel):
    conversation_id: str
    status: str


@router.get("/conversations", response_model=ConversationListResponse)
async def list_conversations(
    request: Request,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> ConversationListResponse:
    user_id = current_user_id(request)
    return ConversationListResponse(
        conversations=[
            ConversationSummary(**item)
            for item in _store.list_for_user(user_id, limit, offset)
        ]
    )


@router.get("/conversations/latest", response_model=ConversationDetail | None)
async def latest_conversation(request: Request) -> ConversationDetail | None:
    user_id = current_user_id(request)
    threads = _store.list_for_user(user_id, limit=1, offset=0)
    if not threads:
        return None
    return await _detail(request, str(threads[0]["conversation_id"]))


async def _detail(request: Request, conversation_id: str) -> ConversationDetail:
    user_id = current_user_id(request)
    if hasattr(_store, "load_thread"):
        try:
            thread = _store.load_thread(conversation_id, user_id=user_id)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return ConversationDetail(**thread)
    try:
        history = _store.recent(conversation_id, user_id=user_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ConversationDetail(
        id=conversation_id,
        title="",
        messages=[ConversationMessage(role=role, content=content) for role, content in history],
    )


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
async def read_conversation(request: Request, conversation_id: str) -> ConversationDetail:
    return await _detail(request, conversation_id)


@router.post("/conversations/{conversation_id}/truncate", response_model=ConversationDetail)
async def truncate_conversation(request: Request, conversation_id: str, body: TruncateRequest) -> ConversationDetail:
    user_id = current_user_id(request)
    try:
        if hasattr(_store, "truncate"):
            _store.truncate(conversation_id, max(0, int(body.keep)), user_id=user_id)
        else:
            history = _store.recent(conversation_id, user_id=user_id)
            keep = max(0, int(body.keep))
            if keep < len(history):
                # SQLite store has no truncate; rebuild the thread with the kept messages.
                _store.delete(conversation_id, user_id=user_id)
                _store.append(conversation_id, history[:keep], user_id=user_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return await _detail(request, conversation_id)


@router.post("/conversations/{conversation_id}/close", response_model=ConversationActionResponse)
async def close_conversation(request: Request, conversation_id: str) -> ConversationActionResponse:
    user_id = current_user_id(request)
    try:
        _store.close(conversation_id, user_id=user_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ConversationActionResponse(conversation_id=conversation_id, status="closed")


@router.delete("/conversations/{conversation_id}", status_code=204)
async def delete_conversation(request: Request, conversation_id: str) -> None:
    user_id = current_user_id(request)
    try:
        _store.delete(conversation_id, user_id=user_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _share_base_url(request: Request) -> str:
    """Where a share link points.

    INDOONE_SHARE_BASE_URL wins, because a proxy can hide the real host. When it is unset the
    link is built from the request that asked for it, which is the host the user is already
    talking to - the old default was a hardcoded indoone.ai, a domain that is not ours any
    more, so every share link the app minted pointed at nothing.
    """
    configured = os.getenv("INDOONE_SHARE_BASE_URL", "").strip()

    if configured:
        return configured.rstrip("/")

    # https, whatever this process thinks it is serving.
    #
    # request.base_url takes its scheme from the request, and behind a proxy that terminates TLS
    # the request arrives over plain http - so every share link was minted as http://. An
    # assistant asked to read one refuses it, and a messaging app will not build a preview card
    # for it either. A proxy that does say what it forwarded is believed; otherwise the public
    # scheme is https, because a share link is only ever handed to someone outside.
    forwarded = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    scheme = forwarded if forwarded in {"http", "https"} else "https"

    host = request.headers.get("x-forwarded-host", "").split(",")[0].strip()
    if not host:
        host = request.url.netloc or request.headers.get("host", "")

    if not host:
        return "https://api.sankalp.indoworkspace.in/share"

    return f"{scheme}://{host}/share"


@router.post("/chat/threads/{thread_id}/share", response_model=ShareLinkResponse)
async def share_thread(request: Request, thread_id: str) -> ShareLinkResponse:
    """Mint a read-only link to this thread.

    The thread is not copied. The link reads the conversation live, so it cannot drift from
    what the owner believes they shared - and deleting the row is how sharing stops.
    """
    user_id = current_user_id(request)

    try:
        share_id = _store.create_share(thread_id, user_id=user_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return ShareLinkResponse(share_url=f"{_share_base_url(request)}/{share_id}")


@router.patch("/chat/threads/{thread_id}", response_model=ConversationActionResponse)
async def rename_thread(
    request: Request, thread_id: str, body: RenameThreadRequest
) -> ConversationActionResponse:
    user_id = current_user_id(request)

    try:
        title = _store.rename(thread_id, body.title, user_id=user_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return ConversationActionResponse(conversation_id=thread_id, status=title)


# A page, not an API: registered without the /api prefix in main.py, because the link people
# paste into a chat is <the host they are using>/share/<id>.
page_router = APIRouter(tags=["share"])


@page_router.get("/share/{share_id}", response_class=HTMLResponse)
async def shared_thread_page(share_id: str) -> HTMLResponse:
    """The read-only transcript page a share link opens.

    Server-rendered from the same store call the JSON endpoint uses, so the page needs no
    JavaScript and has nothing to fetch.
    """
    view = _store.shared_thread_view(share_id)

    if view is None:
        return HTMLResponse(content=render_not_found(), status_code=404)

    return HTMLResponse(
        content=render_share_page(str(view.get("title") or ""), view.get("messages") or [])
    )

@router.get("/chat/shared/{share_id}", response_model=SharedThreadResponse)
async def read_shared_thread(share_id: str) -> SharedThreadResponse:
    """Public and read-only: this is what the link is for.

    Deliberately unauthenticated, and deliberately unable to write. It returns the messages
    and nothing about the owner - no user id, no conversation id, no status.
    """
    view = _store.shared_thread_view(share_id)

    if view is None:
        raise HTTPException(status_code=404, detail="This share link does not exist")

    from app.ai.memory.conversation_store import SHARED_MESSAGE_LIMIT

    # The store hands back one message more than the limit so the page can say it was cut.
    # A JSON caller gets exactly the limit - the extra one is a signal, not content.
    messages = list(view.get("messages") or [])[:SHARED_MESSAGE_LIMIT]

    return SharedThreadResponse(
        title=str(view.get("title") or ""),
        messages=[SharedMessage(role=role, text=text) for role, text in messages],
    )
