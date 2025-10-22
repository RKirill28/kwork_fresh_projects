from services.webshare_proxy.api_service import Proxy, get_proxies

from queue import Queue


def get_proxy_string(proxy: Proxy) -> str:
    """Собирает прокси строку из объекта Proxy"""
    # http://your_user:your_password@your_proxy_url:your_proxy_port
    return (
        f"http://{proxy.username}:{proxy.password}@{proxy.proxy_address}:{proxy.port}/"
    )


def get_queue_proxies() -> Queue[str]:
    """Выдает очередь строк из прокси"""
    proxies = get_proxies()
    res = Queue()
    for proxy in proxies.results:
        res.put(get_proxy_string(proxy))
    return res
