import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.config import settings
from app.core.openai_client import OpenAIClient
from app.db.session import close_db, init_db
from app.main import app
from app.services.cache_service import redis_client
from app.mcp.registry import mcp_registry


@pytest_asyncio.fixture
async def client():
    await init_db()
    await redis_client.connect()
    app.state.openai = OpenAIClient(
        api_key=settings.OPENAI_API_KEY or None,
        base_url=settings.OPENAI_BASE_URL,
    )
    await mcp_registry.initialize()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    await close_db()
    await redis_client.disconnect()
