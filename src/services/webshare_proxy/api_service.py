from logging import getLogger
from config import settings
from pydantic import BaseModel

import requests


class WebshareApiError(Exception):
    """Ошибка в работе в WebshareApiService"""

logger = getLogger(__name__)

class Proxy(BaseModel):
    id: str
    username: str
    password: str
    proxy_address: str
    port: int
    country_code: str
    city_name: str


class ProxyList(BaseModel):
    count: int
    results: list[Proxy]


def get_proxies() -> ProxyList:
    response = requests.get(
        "https://proxy.webshare.io/api/v2/proxy/list/?mode=direct&page=1&page_size=10",
        headers={"Authorization": settings.webshare.api_key},
    )
    if response.status_code != 200:
        logger.error(f'Status code: {response.status_code}')
        raise WebshareApiError(f'Статус код ответа {response.status_code}!')

    logger.info('Successfully got proxy list from api!')

    return ProxyList.model_validate(response.json())
