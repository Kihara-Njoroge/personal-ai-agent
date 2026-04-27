import base64
import logging
from typing import Any, Dict, List, Optional

import httpx
from mcp.server.fastmcp import FastMCP

from app.api.schemas import MCPServiceId
from app.mcp_alt.utils import get_merged_google_credentials_gmail_first, save_mcp_credentials

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("mcp-gmail")

server = FastMCP("gmail")

GMAIL_API_BASE = "https://gmail.googleapis.com/gmail/v1/users/me"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"


async def get_token(user_id: Optional[str] = None, refresh: bool = False) -> Optional[str]:
    """
    Valid Gmail access token: per-user MCP Google rows, then server env (GMAIL_ACCESS_TOKEN / GOOGLE_REFRESH_TOKEN).
    """
    from app.config import settings

    if not user_id:
        pat = (settings.GMAIL_ACCESS_TOKEN or "").strip()
        if pat:
            return pat
        logger.warning("Gmail get_token: no user_id and no GMAIL_ACCESS_TOKEN in env")
        return None

    creds = await get_merged_google_credentials_gmail_first(user_id)

    # Explicit .env override — wins over DB so devs can fix scope issues without re-linking.
    env_access = (settings.GMAIL_ACCESS_TOKEN or "").strip()
    if env_access:
        creds["access_token"] = env_access

    env_refresh = (settings.GOOGLE_REFRESH_TOKEN or "").strip()
    if env_refresh and not creds.get("refresh_token"):
        creds["refresh_token"] = env_refresh

    if creds.get("access_token") and not refresh:
        return str(creds["access_token"])

    refresh_token = (creds.get("refresh_token") or "").strip() or None
    client_id = creds.get("client_id") or settings.GOOGLE_CLIENT_ID
    client_secret = creds.get("client_secret") or settings.GOOGLE_CLIENT_SECRET

    if not refresh_token or not client_id or not client_secret:
        logger.error(
            "Missing Gmail/Google OAuth: need refresh_token (Integrations or GOOGLE_REFRESH_TOKEN in .env) "
            "and GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET"
        )
        return None

    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(
                GOOGLE_TOKEN_URL,
                data={
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "refresh_token": refresh_token,
                    "grant_type": "refresh_token",
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )

        if response.status_code != 200:
            logger.error("Failed to refresh Google token: %s", response.text[:500])
            return None

        token_data = response.json()
        new_access_token = token_data.get("access_token")
        new_refresh_token = token_data.get("refresh_token")

        if not new_access_token:
            logger.error("No access_token in refresh response")
            return None

        creds["access_token"] = new_access_token
        if new_refresh_token:
            creds["refresh_token"] = new_refresh_token
        try:
            await save_mcp_credentials(
                user_id=user_id, server_id=MCPServiceId.GOOGLE, credentials=creds
            )
        except Exception:
            logger.warning("Could not persist refreshed Google token", exc_info=True)
        return str(new_access_token)

    except Exception:
        logger.exception("Error refreshing Gmail token")
        return None

async def get_headers(user_id: Optional[str] = None, refresh: bool = False) -> Dict[str, str]:
    try:
        token = await get_token(user_id, refresh=refresh)
        if token:
            return {"Authorization": f"Bearer {token}"}
        return {}
    except Exception as e:
        logger.exception("Error getting Gmail headers")
        return {}


async def _gmail_threads_list(
    user_id: Optional[str], query: str, max_results: int
) -> Dict[str, Any]:
    """GET /threads — returns structured errors instead of raising (avoids ToolError on 403)."""
    headers = await get_headers(user_id)
    if not headers.get("Authorization"):
        return {
            "ok": False,
            "error": "not_configured",
            "message": (
                "No Gmail API token found for this user. App login with Google does not store inbox credentials. "
                "Use Integrations → Google OAuth (with Gmail scope), or set GMAIL_ACCESS_TOKEN / "
                "GOOGLE_REFRESH_TOKEN in the backend environment."
            ),
        }
    params = {"q": query, "maxResults": min(max_results, 100)}

    async def _get(h: Dict[str, str]) -> httpx.Response:
        async with httpx.AsyncClient(timeout=30.0, headers=h) as client:
            return await client.get(f"{GMAIL_API_BASE}/threads", params=params)

    r = await _get(headers)
    if r.status_code == 401:
        logger.info("Gmail 401 on threads list, refreshing token...")
        r = await _get(await get_headers(user_id, refresh=True))
    elif r.status_code == 403:
        logger.info("Gmail 403 on threads list, retrying after token refresh...")
        r = await _get(await get_headers(user_id, refresh=True))

    if r.status_code == 403:
        try:
            msg = (r.json().get("error") or {}).get("message") or r.text[:500]
        except Exception:
            msg = (r.text or "")[:500]
        return {
            "ok": False,
            "error": "forbidden",
            "status_code": 403,
            "message": (
                msg
                or "Gmail API 403. Common causes: Gmail API not enabled in Google Cloud; OAuth scopes "
                "missing gmail.readonly; or the access_token came from a calendar-only login — "
                "re-link Gmail or set GMAIL_ACCESS_TOKEN with a Gmail-scoped token."
            ),
        }
    if r.status_code >= 400:
        return {
            "ok": False,
            "error": "upstream_error",
            "status_code": r.status_code,
            "message": (r.text or "")[:1000],
        }
    return {"ok": True, "threads": r.json().get("threads", [])}


@server.tool()
async def list_threads(query: str = "is:unread", max_results: int = 10, user_id: Optional[str] = None) -> Dict[str, Any]:
    """List recent email threads."""
    return await _gmail_threads_list(user_id, query, max_results)


@server.tool()
async def gmail_search(query: str, max_results: int = 10, user_id: Optional[str] = None) -> Dict[str, Any]:
    """Search for email threads."""
    return await _gmail_threads_list(user_id, query, max_results)


@server.tool()
async def gmail_summarize_threads(days_back: int = 1, max_threads: int = 5, user_id: Optional[str] = None) -> Dict[str, Any]:
    """Summarize recent threads."""
    return await _gmail_threads_list(user_id, f"newer_than:{days_back}d", max_threads)

@server.tool()
async def gmail_get_thread(thread_id: str, user_id: Optional[str] = None) -> Dict[str, Any]:
    """Get all messages in a thread."""
    headers = await get_headers(user_id)
    async with httpx.AsyncClient(timeout=30.0, headers=headers) as client:
        r = await client.get(f"{GMAIL_API_BASE}/threads/{thread_id}")
        
        if r.status_code == 401:
            logger.info("Gmail 401, refreshing token...")
            new_headers = await get_headers(user_id, refresh=True)
            async with httpx.AsyncClient(timeout=30.0, headers=new_headers) as client_retry:
                r = await client_retry.get(f"{GMAIL_API_BASE}/threads/{thread_id}")

        r.raise_for_status()
        return {"ok": True, "thread": r.json()}

@server.tool()
async def gmail_get_message(message_id: str, user_id: Optional[str] = None) -> Dict[str, Any]:
    """Get a single email message by ID."""
    headers = await get_headers(user_id)
    async with httpx.AsyncClient(timeout=30.0, headers=headers) as client:
        r = await client.get(f"{GMAIL_API_BASE}/messages/{message_id}")
        
        if r.status_code == 401:
            logger.info("Gmail 401, refreshing token...")
            new_headers = await get_headers(user_id, refresh=True)
            async with httpx.AsyncClient(timeout=30.0, headers=new_headers) as client_retry:
                r = await client_retry.get(f"{GMAIL_API_BASE}/messages/{message_id}")

        r.raise_for_status()
        return {"ok": True, "message": r.json()}

@server.tool()
async def gmail_create_draft(to: str, subject: str, body: str, user_id: Optional[str] = None) -> Dict[str, Any]:
    """Create a draft email."""
    headers = await get_headers(user_id)
    async with httpx.AsyncClient(timeout=30.0, headers=headers) as client:
        raw_email = (
            f"From: me\r\n"
            f"To: {to}\r\n"
            f"Subject: {subject}\r\n\r\n"
            f"{body}"
        ).encode("utf-8")
        payload = {"raw": base64.urlsafe_b64encode(raw_email).decode("ascii")}
        r = await client.post(f"{GMAIL_API_BASE}/drafts", json={'message': payload})
        
        if r.status_code == 401:
            logger.info("Gmail 401, refreshing token...")
            new_headers = await get_headers(user_id, refresh=True)
            async with httpx.AsyncClient(timeout=30.0, headers=new_headers) as client_retry:
                r = await client_retry.post(f"{GMAIL_API_BASE}/drafts", json={'message': payload})

        r.raise_for_status()
        return {"ok": True, "result": r.json()}

@server.tool()
async def gmail_send_email(to: str, subject: str, body: str, user_id: Optional[str] = None) -> Dict[str, Any]:
    """Send an email."""
    headers = await get_headers(user_id)
    async with httpx.AsyncClient(timeout=30.0, headers=headers) as client:
        raw_email = (
            f"From: me\r\n"
            f"To: {to}\r\n"
            f"Subject: {subject}\r\n\r\n"
            f"{body}"
        ).encode("utf-8")
        payload = {"raw": base64.urlsafe_b64encode(raw_email).decode("ascii")}
        r = await client.post(f"{GMAIL_API_BASE}/messages/send", json=payload)
        
        if r.status_code == 401:
            logger.info("Gmail 401, refreshing token...")
            new_headers = await get_headers(user_id, refresh=True)
            async with httpx.AsyncClient(timeout=30.0, headers=new_headers) as client_retry:
                r = await client_retry.post(f"{GMAIL_API_BASE}/messages/send", json=payload)

        r.raise_for_status()
        return {"ok": True, "result": r.json()}

if __name__ == "__main__":
    from mcp.server.stdio import stdio_server
    import asyncio

    async def main():
        async with stdio_server() as (read_stream, write_stream):
            await server.run(read_stream, write_stream, server.create_initialization_options())
    
    asyncio.run(main())
