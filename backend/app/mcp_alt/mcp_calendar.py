import logging
from datetime import datetime, timedelta, timezone
from typing import Optional, Any, Dict, List

from mcp.server.fastmcp import FastMCP
from googleapiclient.discovery import build
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request

from app.mcp_alt.utils import get_merged_google_credentials_calendar_first, save_mcp_credentials
from app.api.schemas import MCPServiceId

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("mcp-calendar")

server = FastMCP("calendar")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_rfc3339_utc(value: str) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    s = value.strip()
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _to_rfc3339_z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


async def get_calendar_service(user_id: Optional[str] = None):


    if not user_id:
        logger.exception("Error refreshing Calender token: No user ID provided")
        return None
    creds_data = await get_merged_google_credentials_calendar_first(user_id)
    from app.config import settings

    cal_env = (settings.GOOGLE_CALENDAR_ACCESS_TOKEN or "").strip()
    if cal_env:
        creds_data["access_token"] = cal_env
    if not creds_data.get("refresh_token") and settings.GOOGLE_REFRESH_TOKEN:
        creds_data["refresh_token"] = settings.GOOGLE_REFRESH_TOKEN.strip()

    token = creds_data.get("access_token")
    refresh_token = creds_data.get("refresh_token")
    client_id = creds_data.get("client_id") or settings.GOOGLE_CLIENT_ID
    client_secret = creds_data.get("client_secret") or settings.GOOGLE_CLIENT_SECRET

    if not token and not refresh_token:
        return None

    creds_obj = Credentials(
        token=token,
        refresh_token=refresh_token,
        client_id=client_id,
        client_secret=client_secret,
        token_uri="https://oauth2.googleapis.com/token",
    )

    # Handle refresh if needed
    if creds_obj.expired and creds_obj.refresh_token:
        try:
            creds_obj.refresh(Request())
            if user_id and creds_data:
                creds_data["access_token"] = creds_obj.token
                await save_mcp_credentials(user_id, MCPServiceId.GOOGLE, creds_data)
        except Exception as e:
            logger.error(f"Failed to refresh calendar token: {e}")

    return build("calendar", "v3", credentials=creds_obj)

@server.tool()
async def list_events(time_min: Optional[str] = None, time_max: Optional[str] = None, max_results: int = 20, user_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """List calendar events in a bounded window; defaults to now → +21d. Past `time_min` values far in the past are clamped so Google does not return the oldest 20 events first."""
    service = await get_calendar_service(user_id)
    if not service:
        return {"ok": False, "error": "not_configured", "message": "Google Calendar not configured."}

    now = _utc_now()
    default_min = _to_rfc3339_z(now)
    default_max = _to_rfc3339_z(now + timedelta(days=21))

    eff_min = (time_min or default_min).strip()
    eff_max = (time_max or default_max).strip()

    p_min = _parse_rfc3339_utc(eff_min) or now
    if p_min < now - timedelta(days=366):
        logger.warning("list_events: time_min %s is far in the past; clamping to now", eff_min)
        eff_min = default_min
        p_min = now

    p_max = _parse_rfc3339_utc(eff_max) or _parse_rfc3339_utc(default_max)
    if p_max is None or p_max < p_min:
        eff_max = _to_rfc3339_z(p_min + timedelta(days=21))

    events_result = service.events().list(
        calendarId="primary",
        timeMin=eff_min,
        timeMax=eff_max,
        maxResults=max_results,
        singleEvents=True,
        orderBy="startTime",
    ).execute()
    return events_result.get("items", []) or []

@server.tool()
async def detect_overlaps(events: List[Dict[str, Any]], user_id: Optional[str] = None) -> Dict[str, Any]:
    """Find overlapping event intervals (logic stub)."""
    overlaps = []
    for i, a in enumerate(events):
        for j, b in enumerate(events):
            if j <= i: continue
            overlaps.append({"pair": (i, j), "note": "Overlap detection logic is a stub."})
    return {"ok": True, "overlaps": overlaps, "event_count": len(events)}

@server.tool()
async def calendar_fetch_events(
    start_date: Optional[str] = None, 
    end_date: Optional[str] = None, 
    date: Optional[str] = None,
    max_results: int = 20, 
    user_id: Optional[str] = None
) -> Dict[str, Any]:
    """Get events from the primary calendar."""
    service = await get_calendar_service(user_id)
    if not service:
        return {"ok": False, "error": "not_configured", "message": "Google Calendar not configured."}
    
    # Handle the case where the planner provides 'date' instead of start/end dates
    if date:
        target_date = date
        if date.lower() == "today":
            target_date = _utc_now().strftime("%Y-%m-%d")
        elif date.lower() == "tomorrow":
            target_date = (_utc_now() + timedelta(days=1)).strftime("%Y-%m-%d")

        if not start_date:
            start_date = f"{target_date}T00:00:00Z"
        if not end_date:
            end_date = f"{target_date}T23:59:59Z"

    if not start_date or not end_date:
        return {
            "ok": False,
            "error": "missing_parameters",
            "message": "Either 'start_date' and 'end_date' must be provided, or 'date' must be provided.",
        }

    now = _utc_now()
    s_end = _parse_rfc3339_utc(end_date)
    if s_end is not None and s_end < now - timedelta(days=14):
        logger.warning(
            "calendar_fetch_events: window end %s is stale; using now → +3d UTC",
            end_date,
        )
        start_date = _to_rfc3339_z(now)
        end_date = _to_rfc3339_z(now + timedelta(days=3))

    events_result = service.events().list(
        calendarId="primary",
        timeMin=start_date,
        timeMax=end_date,
        maxResults=max_results,
        singleEvents=True,
        orderBy="startTime",
    ).execute()
    return {"ok": True, "events": events_result.get("items", []) or []}

@server.tool()
async def calendar_find_free_slots(date: str, duration_minutes: int, user_id: Optional[str] = None) -> Dict[str, Any]:
    """Find available time slots (mock)."""
    return {"ok": True, "message": "Free slot finding is a mock and not fully implemented."}

@server.tool()
async def calendar_create_event(title: str, start_time: str, end_time: str, attendees: Optional[List[str]] = None, user_id: Optional[str] = None) -> Dict[str, Any]:
    """Create a new event."""
    service = await get_calendar_service(user_id)
    if not service:
        return {"ok": False, "error": "not_configured", "message": "Google Calendar not configured."}
    
    event = {
        "summary": title,
        "start": {"dateTime": start_time},
        "end": {"dateTime": end_time},
        "attendees": [{"email": e} for e in (attendees or [])]
    }
    result = service.events().insert(calendarId="primary", body=event).execute()
    return {"ok": True, "event": result}

@server.tool()
async def calendar_get_event(event_id: str, user_id: Optional[str] = None) -> Dict[str, Any]:
    """Get a single event by ID."""
    service = await get_calendar_service(user_id)
    if not service:
        return {"ok": False, "error": "not_configured", "message": "Google Calendar not configured."}
    
    result = service.events().get(calendarId="primary", eventId=event_id).execute()
    return {"ok": True, "event": result}

@server.tool()
async def calendar_update_event(event_id: str, title: Optional[str] = None, start_time: Optional[str] = None, end_time: Optional[str] = None, user_id: Optional[str] = None) -> Dict[str, Any]:
    """Update an event."""
    service = await get_calendar_service(user_id)
    if not service:
        return {"ok": False, "error": "not_configured", "message": "Google Calendar not configured."}
    
    event = service.events().get(calendarId="primary", eventId=event_id).execute()
    if title: event["summary"] = title
    if start_time: event["start"]["dateTime"] = start_time
    if end_time: event["end"]["dateTime"] = end_time
    
    result = service.events().update(calendarId="primary", eventId=event_id, body=event).execute()
    return {"ok": True, "event": result}

@server.tool()
async def calendar_delete_event(event_id: str, user_id: Optional[str] = None) -> Dict[str, Any]:
    """Delete an event."""
    service = await get_calendar_service(user_id)
    if not service:
        return {"ok": False, "error": "not_configured", "message": "Google Calendar not configured."}
    
    service.events().delete(calendarId="primary", eventId=event_id).execute()
    return {"ok": True, "status": "deleted"}

if __name__ == "__main__":
    from mcp.server.stdio import stdio_server
    import asyncio

    async def main():
        async with stdio_server() as (read_stream, write_stream):
            await server.run(read_stream, write_stream, server.create_initialization_options())
    
    asyncio.run(main())
