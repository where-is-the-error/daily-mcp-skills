import os


def load_config():
    """앱을 시작할 때 한 번만 읽는다 — 모듈을 import 한다고 죽지 않는다."""
    return {
        "database_url": os.environ["DATABASE_URL"],
        "redis_url": os.environ["REDIS_URL"],
        "jwt_secret": os.environ["JWT_SECRET"],
        "sentry_dsn": os.environ["SENTRY_DSN"],
        "port": int(os.getenv("API_PORT", "8000")),
    }


def debug_dump(config):
    print({k: ("<가림>" if "secret" in k or "url" in k else v) for k, v in config.items()})
