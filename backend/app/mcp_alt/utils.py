from uuid import UUID
from typing import Any, Dict, List, Optional
from app.db.database import get_db
from app.db.repositories.mcp_credential_repository import MCPCredentialRepository
from app.api.schemas import MCPServiceId
import contextlib

@contextlib.asynccontextmanager
async def get_db_session():
    async for db in get_db():
        yield db

async def get_mcp_credentials(user_id: str, server_id: MCPServiceId) -> Dict[str, Any]:
    """Fetch credentials for a specific user and server from the database."""
    try:
        uid = UUID(user_id)
        async with get_db_session() as db:
            creds = await MCPCredentialRepository.get_by_user_and_server(db, uid, server_id)
            return creds.credentials if creds else {}
    except Exception:
        return {}


def _merge_rows_in_order(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """First row wins per key — pass rows in priority order for access_token / refresh_token."""
    merged: Dict[str, Any] = {}
    for row in rows:
        for k, v in (row or {}).items():
            if v is None or v == "":
                continue
            if k not in merged:
                merged[k] = v
    return merged


async def get_merged_google_credentials_gmail_first(user_id: str) -> Dict[str, Any]:
    """
    Merge Google OAuth rows with **Gmail-first** priority so `access_token` is not taken from a
    calendar-only OAuth response on the `google` row (that causes Gmail API **403**).
    """
    rows = [
        await get_mcp_credentials(user_id, MCPServiceId.GMAIL),
        await get_mcp_credentials(user_id, MCPServiceId.GOOGLE),
        await get_mcp_credentials(user_id, MCPServiceId.CALENDAR),
    ]
    return _merge_rows_in_order(rows)


async def get_merged_google_credentials_calendar_first(user_id: str) -> Dict[str, Any]:
    """Calendar-first merge for Calendar API calls (same rationale as Gmail-first)."""
    rows = [
        await get_mcp_credentials(user_id, MCPServiceId.CALENDAR),
        await get_mcp_credentials(user_id, MCPServiceId.GOOGLE),
        await get_mcp_credentials(user_id, MCPServiceId.GMAIL),
    ]
    return _merge_rows_in_order(rows)

async def save_mcp_credentials(user_id: str, server_id: MCPServiceId, credentials: Dict[str, Any]) -> None:
    """Save or update credentials for a specific user and server in the database."""
    try:
        uid = UUID(user_id)
        async with get_db_session() as db:
            existing = await MCPCredentialRepository.get_by_user_and_server(db, uid, server_id)
            if existing:
                await MCPCredentialRepository.update(db, existing.id, credentials)
            else:
                await MCPCredentialRepository.create(db, uid, server_id, credentials)
            await db.commit()
    except Exception as e:
        import logging
        logging.getLogger("mcp-utils").error(f"Failed to save credentials: {e}")
