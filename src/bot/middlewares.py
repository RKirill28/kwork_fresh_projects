from queue import Queue
from aiogram import BaseMiddleware
from typing import Callable, Awaitable, Dict, Any

from aiogram.types import CallbackQuery, Message

from services.kwork_api_service import KworkApiService


class DIMiddleware(BaseMiddleware):
    def __init__(self, proxies: Queue[str] | None = None):
        self.proxies = proxies

    async def __call__(
        self,
        handler: Callable[[Any, Dict[str, Any]], Awaitable[Any]],
        event: Message | CallbackQuery,
        data: Dict[str, Any],
    ) -> Any:
        api_service = KworkApiService(self.proxies is not None)
        data["api_service"] = api_service

        res = await handler(event, data)

        await data["api_service"]._client.aclose()
        return res
