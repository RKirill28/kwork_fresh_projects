from logging import getLogger
import httpx
import json

from abc import ABC, abstractmethod
from queue import Queue, Empty

from business.models.category import ApiResponse, CategoryData
from business.category_rules import _get_query_string_by_category

from services.webshare_proxy import proxy_format


logger = getLogger(__name__)


class KworkApiError(Exception):
    """Ошибка при работе с API Kwork"""


class KworkConnectionError(KworkApiError):
    """Ошибка при соеденение с Kwrork API"""


class KworkApiBan(Exception):
    """Нет доступа к API Kwork"""


class KworkProxyLimited(Exception):
    """Закончились прокси, запрос к API не выполнен"""


class IKworkApiService(ABC):
    @abstractmethod
    async def update_proxy(cls) -> None:
        """Меняет текущее прокси на следющее"""
        pass

    @abstractmethod
    async def _get_json(self, response: httpx.Response) -> None:
        pass

    @abstractmethod
    async def _create_client_by_proxy(self) -> None:
        pass

    @abstractmethod
    async def _get_response(self, url: str) -> httpx.Response:
        pass

    @abstractmethod
    async def _try_get_response(self, url: str) -> httpx.Response:
        pass

    @abstractmethod
    async def get_project_by_page(
        self, category: CategoryData, page: int = 1
    ) -> ApiResponse:
        """Получает json c проектами на бирже указанной категории и страницы"""
        pass


class KworkApiService(IKworkApiService):
    proxies: Queue[str] = proxy_format.get_queue_proxies()
    curr_proxy: str = proxies.get()

    def __init__(self, proxy: bool) -> None:
        if proxy:
            self._create_client_by_proxy()
        else:
            self._client = httpx.AsyncClient()

    @classmethod
    def update_proxy(cls) -> None:
        cls.curr_proxy = cls.proxies.get()

    def _create_client_by_proxy(self) -> None:
        self._client = httpx.AsyncClient(
            proxy=KworkApiService.curr_proxy
        )

    async def _get_json(self, response: httpx.Response) -> dict:
        try:
            return response.json()
        except json.JSONDecodeError as e:
            logger.error(f'Did not get json from respone: {e}')
            raise KworkApiError("Не удалось получить json из ответа.")

    async def _get_response(self, url: str) -> httpx.Response:
        try:
            res = await self._client.post(url)
            if res.status_code == 403:
                logger.info('Banned.')
                raise KworkApiBan
            elif res.status_code != 200:
                logger.error(f'Status code respone: {res.status_code}')
                raise KworkApiError(f"Код ответа: {res.status_code}")

            try:
                await res.aread()
            except httpx.ReadError as e:
                logger.error(f'Read data error: {e}')
                raise KworkApiError("Ошибка при чтении данных из ответа.")
            return res
        except httpx.HTTPError as e:
            logger.error(f'Undefined error: {e}')
            raise KworkApiError(f"Неизвестная ошибка:\n{e}")

    async def _try_get_response(self, url: str) -> httpx.Response:
        """Пробует сделать запрос к API, если не получается меняет proxy"""
        while True:
            try:
                res = await self._get_response(url)
                return res
            except httpx.ProxyError:
                try:
                    KworkApiService.update_proxy()
                    self._create_client_by_proxy()
                    logger.info(f'Changed proxy to {KworkApiService.curr_proxy}')
                except Empty:
                    raise KworkProxyLimited

    async def client_close(self) -> None:
        await self._client.aclose()

    async def get_project_by_page(
        self, category: CategoryData, page: int = 1
    ) -> ApiResponse:
        response = await self._try_get_response(
            url=f"https://kwork.ru/projects?page={page}"
            + _get_query_string_by_category(category=category),
        )
        json_res = await self._get_json(response)
        logger.info('Successfully got projects!')

        return ApiResponse(json_res, category)
