import logging
from typing import Any, Dict, List

from openai import AsyncOpenAI

from app.config import settings

logger = logging.getLogger(__name__)


class OpenAIClient:
    """OpenAI Chat Completions via the official API (or a compatible `base_url`)."""

    def __init__(self, api_key: str | None = None, base_url: str | None = None):
        api_key = api_key or settings.OPENAI_API_KEY
        base_url = base_url or settings.OPENAI_BASE_URL

        if not api_key:
            logger.warning("OPENAI_API_KEY is not set!")

        self.client = AsyncOpenAI(
            api_key=api_key,
            base_url=base_url,
        )

    async def complete(self, messages: List[Dict[str, str]], **kwargs) -> Dict[str, Any]:
        try:
            response = await self.client.chat.completions.create(
                model=kwargs.get("model", settings.OPENAI_DEFAULT_MODEL),
                messages=messages,
                **{k: v for k, v in kwargs.items() if k != "model"},
            )
            return response.model_dump()
        except Exception as e:
            logger.error("OpenAI API error: %s", str(e))
            raise
