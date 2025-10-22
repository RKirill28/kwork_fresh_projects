import asyncio
from typing import Awaitable, Callable, Iterable

from business.models.category import CategoryData

from services.main import get_first_project, parse_kwork
from business.models.project import ProjectData
from services.kwork_api_service import IKworkApiService
from services.storage_service import save_last_project_by_user_id


class ParserServiceError(Exception):
    """Какая-та ошибка в работе ParserService"""


class ParserService:
    """Оркестрация парсера"""
    def __init__(
        self,
        api_service: IKworkApiService,
        on_new_project: Callable[[ProjectData], Awaitable[None]],
        sleep: int,
        user_id: int,
    ) -> None:
        self._api_service = api_service
        self._on_new_project = on_new_project
        self._user_id = user_id
        self._task: asyncio.Task | None = None
        self._sleep = sleep
        self._state = False

    def get_state(self) -> bool:
        """Отдает состояние парсера"""
        return self._state

    async def _parse_first_project(
        self, cats: Iterable[CategoryData], user_id: int
    ) -> None:
        project = await get_first_project(self._api_service, cats)
        save_last_project_by_user_id(user_id, project)

    async def _parse(self, cats: Iterable[CategoryData]) -> None:
        try:
            while True:
                projects = await parse_kwork(self._api_service, cats, self._user_id)
                for project in projects:
                    await self._on_new_project(project)

                await asyncio.sleep(self._sleep)
        except asyncio.CancelledError:
            return

    async def start(self, cats: Iterable[CategoryData]) -> asyncio.Task:
        """Запускает парсер: создает асинхронную задачу и выполняет ее"""
        self._state = True
        await self._parse_first_project(cats, self._user_id)
        self._task = asyncio.create_task(self._parse(cats))
        return self._task

    async def stop(self) -> None:
        """Останавливает парсер: делает запрос на отключени асинхронной задачи и дожидается ее отключения"""
        self._task.cancel()
        while self._task.cancelled():
            self._state = False
            return
