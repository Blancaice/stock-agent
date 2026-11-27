"""配置管理"""

import os
from pathlib import Path

from dotenv import load_dotenv

# 加载 .env 文件
load_dotenv(Path(__file__).parent.parent.parent / ".env")


def _fix_invalid_ssl_cert_env() -> None:
    """修正 Conda/系统遗留的无效 SSL 证书环境变量。

    httpx/openai 会优先读取 SSL_CERT_FILE。若该变量指向不存在的文件，
    ChatOpenAI 初始化会抛 FileNotFoundError。
    """
    for env_name in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE"):
        cert_path = os.getenv(env_name)
        if cert_path and not Path(cert_path).exists():
            try:
                import certifi

                os.environ[env_name] = certifi.where()
            except Exception:
                os.environ.pop(env_name, None)


_fix_invalid_ssl_cert_env()


class Settings:
    """应用配置"""

    # LLM 配置
    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")
    OPENAI_BASE_URL: str = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    OPENAI_MODEL: str = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

    # Redis 配置
    REDIS_URL: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")

    # 数据源配置
    FUYAO_API_KEY: str = (
        os.getenv("HITHINK_FINANCE_API_KEY", "")
        or os.getenv("FUYAO_API_KEY", "")
        or os.getenv("FUYAO_TOKEN", "")
    )

    # 缓存配置
    CACHE_ENABLED: bool = os.getenv("CACHE_ENABLED", "true").lower() == "true"
    CACHE_TTL: int = int(os.getenv("CACHE_TTL", "3600"))  # 1 小时
    # 多个应用共用同一 Redis 时，用前缀隔离 key；v1 便于未来整体失效。
    CACHE_KEY_PREFIX: str = os.getenv("CACHE_KEY_PREFIX", "aresearch:v1")
    # Redis 断线后最多每 N 秒重试一次，避免每个请求都去撞一个挂掉的实例。
    CACHE_RECONNECT_SECONDS: int = int(os.getenv("CACHE_RECONNECT_SECONDS", "10"))
    # 给 TTL 加 0~10% 抖动，避免同一批 key 同时过期造成缓存雪崩。
    CACHE_TTL_JITTER: float = float(os.getenv("CACHE_TTL_JITTER", "0.1"))
    # 分布式单飞锁：锁的存活时间、等待别人回源的最长时间、轮询间隔。
    CACHE_LOCK_TTL: int = int(os.getenv("CACHE_LOCK_TTL", "30"))
    CACHE_LOCK_WAIT_SECONDS: float = float(os.getenv("CACHE_LOCK_WAIT_SECONDS", "20"))
    CACHE_LOCK_POLL_SECONDS: float = float(os.getenv("CACHE_LOCK_POLL_SECONDS", "0.2"))

    # Redis 连接参数（秒 / 连接数）
    REDIS_CONNECT_TIMEOUT: float = float(os.getenv("REDIS_CONNECT_TIMEOUT", "1.0"))
    REDIS_SOCKET_TIMEOUT: float = float(os.getenv("REDIS_SOCKET_TIMEOUT", "1.5"))
    REDIS_MAX_CONNECTIONS: int = int(os.getenv("REDIS_MAX_CONNECTIONS", "20"))

    # 数据库：生产用 MySQL，留空回退 SQLite（本地开发/测试）。
    # 示例：mysql+pymysql://aresearch:password@127.0.0.1:3306/aresearch?charset=utf8mb4
    DATABASE_URL: str = os.getenv("DATABASE_URL", "")
    DATABASE_POOL_SIZE: int = int(os.getenv("DATABASE_POOL_SIZE", "5"))
    DATABASE_MAX_OVERFLOW: int = int(os.getenv("DATABASE_MAX_OVERFLOW", "10"))

    # SQLite 持久化路径（仅当 DATABASE_URL 为空时使用）。留空使用默认 data/app.db。
    APP_DB_PATH: str = os.getenv("APP_DB_PATH", "")

    @property
    def llm_config(self) -> dict:
        """获取 LLM 配置"""
        return {
            "api_key": self.OPENAI_API_KEY,
            "base_url": self.OPENAI_BASE_URL,
            "model": self.OPENAI_MODEL,
        }


settings = Settings()

