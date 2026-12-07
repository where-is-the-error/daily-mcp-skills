import os

DATABASE_URL = os.environ["DATABASE_URL"]
JWT_SECRET = os.getenv("JWT_SECRET", "dev-secret")
PORT = int(os.getenv("PORT", "8000"))


def debug_dump():
    print(os.environ)
