
import logging
from uuid import UUID

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from langgraph.graph import StateGraph
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.managerial_agent import create_managerial_graph
from app.agents.state import AgentState
from app.api.deps import get_db, get_user_for_access_token
from app.config import settings
from app.db.repositories.chat_history_repository import ChatHistoryRepository
from app.db.repositories.session_repository import SessionRepository
from app.utils.serialization import make_serializable
from app.utils.validators import parse_bearer_token

logger = logging.getLogger(__name__)

router = APIRouter()


def get_managerial_graph():
    graph = create_managerial_graph()
    return graph


@router.websocket("/chat")
async def chat_socket(
    websocket: WebSocket,
    graph: StateGraph = Depends(get_managerial_graph),
    db: AsyncSession = Depends(get_db),
):
    try:
        raw = websocket.cookies.get("access_token") or parse_bearer_token(
            websocket.headers.get("Authorization")
        )
        if not raw:
            await websocket.close(code=4001, reason="Not authenticated")
            return
        user = await get_user_for_access_token(db, raw)
    except Exception:
        await websocket.close(code=4001, reason="Authentication failed")
        return

    user_id = user.id

    await websocket.accept()

    try:
        while True:
            data = await websocket.receive_json()
            message = data.get("message")
            client_session_id = data.get("session_id")

            session_id: UUID | None = None
            if client_session_id:
                try:
                    session_id = UUID(client_session_id)
                except ValueError:
                    await websocket.send_json({"error": "Invalid session ID format"})
                    continue

            if session_id is None:
                new_session = await SessionRepository.create(db, user_id=user_id)
                session_id = new_session.id
                await websocket.send_json({"type": "session_created", "session_id": str(session_id)})
            else:
                session = await SessionRepository.get_by_id(db, session_id)
                if not session or session.user_id != user_id:
                    await websocket.send_json({"error": "Invalid session ID"})
                    continue

            chat_history = await ChatHistoryRepository.get_history(db, str(session_id))

            user_context = {
                "name": user.name,
                "email": user.email,
                "timezone": user.timezone or "UTC",
                "default_github_repo": user.default_github_repo,
                "default_notion_db": user.default_notion_db,
            }

            initial_state: AgentState = {
                "user_id": str(user_id),
                "google_id": user.google_id or "none",
                "user_context": user_context,
                "user_input": message,
                "session_id": str(session_id),
                "chat_history": chat_history or [],
                "results": [],
                "needs_clarification": False,
                "validated_intent": None,
                "intent_confidence": 0.0,
                "clarification_question": None,
                "plan_id": None,
                "tasks": [],
                "task_status": {},
                "execution_order": [],
                "current_task_index": 0,
                "completed_tasks": [],
                "failed_tasks": [],
                "task_results": {},
                "final_response": None,
                "error": None,
                "iteration": 0,
                "max_iterations": settings.MAX_EXECUTION_ITERATIONS,
            }

            last_step: dict | None = None
            async for step in graph.astream(initial_state):
                await websocket.send_json(make_serializable(step))
                last_step = step

            if last_step:
                final_response = list(last_step.values())[0].get("final_response") or "Completed."
            else:
                final_response = "Completed."

            await ChatHistoryRepository.add_message(db, str(session_id), "user", message)
            await ChatHistoryRepository.add_message(db, str(session_id), "agent", final_response)

            await websocket.send_json(
                {"type": "final_response", "message": final_response, "session_id": str(session_id)}
            )

    except WebSocketDisconnect:
        logger.info("WebSocket disconnected for user %s", user_id)
    except Exception as e:
        logger.exception("WebSocket chat error")
        try:
            await websocket.send_json({"type": "error", "message": str(e)})
        except Exception:
            pass
        try:
            await websocket.close(code=1011)
        except Exception:
            pass
