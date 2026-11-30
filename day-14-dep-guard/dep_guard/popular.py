"""자주 쓰이는 패키지 이름 — 타이포스쿼트를 재는 기준점.

목록은 2026-11-30 에 npm·PyPI 에서 실제로 널리 쓰이는 이름을 손으로 골라 적은 것이다.
'인기'의 근거는 다운로드 수가 아니라 **이 목록에 있다는 사실**뿐이다 — 그래서 규칙 이름도
`typosquat-near-popular` 이지 '악성'이 아니다. 목록에 없는 이름은 이 규칙이 침묵한다.
"""

from __future__ import annotations

NPM_POPULAR: tuple[str, ...] = tuple(dict.fromkeys((
    "lodash", "react", "react-dom", "express", "axios", "chalk", "commander", "debug",
    "request", "moment", "uuid", "async", "bluebird", "fs-extra", "glob", "minimist",
    "yargs", "dotenv", "jsonwebtoken", "bcrypt", "bcryptjs", "mongoose", "sequelize", "pg",
    "mysql", "mysql2", "redis", "socket.io", "cors", "body-parser", "morgan", "helmet",
    "nodemon", "jest", "mocha", "chai", "eslint", "prettier", "typescript", "webpack",
    "vite", "rollup", "next", "nuxt", "vue", "svelte", "jquery", "bootstrap",
    "tailwindcss", "postcss", "sass", "node-sass", "less", "gulp", "grunt", "browserify",
    "pm2", "node-fetch", "cross-fetch", "superagent", "got", "form-data", "qs", "cheerio",
    "jsdom", "puppeteer", "playwright", "sharp", "canvas", "nodemailer", "twilio", "stripe",
    "firebase", "aws-sdk", "googleapis", "ws", "http-proxy", "compression", "cookie-parser",
    "express-session", "passport", "passport-local", "multer", "validator", "joi", "yup",
    "zod", "classnames", "styled-components", "framer-motion", "d3", "chart.js", "three",
    "redux", "react-redux", "mobx", "zustand", "react-router", "react-router-dom", "vue-router",
    "pinia", "vuex", "i18next", "dayjs", "date-fns", "luxon", "numeral", "slugify", "nanoid",
    "rimraf", "mkdirp", "globby", "fast-glob", "chokidar", "concurrently", "cross-env",
    "ts-node", "ts-jest", "left-pad", "event-stream", "colors", "faker", "node-uuid",
    "crypto-js", "supertest", "csv-parse", "tslib", "esbuild", "node-gyp", "prebuild-install",
)))

PYPI_POPULAR: tuple[str, ...] = tuple(dict.fromkeys((
    "requests", "urllib3", "certifi", "idna", "charset-normalizer", "setuptools", "wheel",
    "pip", "numpy", "pandas", "scipy", "matplotlib", "seaborn", "scikit-learn", "tensorflow",
    "torch", "flask", "django", "fastapi", "starlette", "uvicorn", "gunicorn", "pydantic",
    "sqlalchemy", "psycopg2", "psycopg2-binary", "pymysql", "redis", "celery", "kombu",
    "boto3", "botocore", "google-cloud-storage", "openai", "anthropic", "langchain",
    "transformers", "huggingface-hub", "pillow", "opencv-python", "pyyaml", "toml", "tomli",
    "click", "typer", "rich", "tqdm", "attrs", "pytz", "python-dateutil", "six", "packaging",
    "jinja2", "markupsafe", "werkzeug", "itsdangerous", "wtforms", "aiohttp", "httpx",
    "websockets", "beautifulsoup4", "lxml", "scrapy", "selenium", "playwright", "pytest",
    "pytest-cov", "coverage", "mypy", "ruff", "black", "flake8", "isort", "pylint",
    "pre-commit", "tox", "nox", "poetry", "pipenv", "virtualenv", "cryptography", "pyopenssl",
    "bcrypt", "passlib", "pyjwt", "python-dotenv", "loguru", "structlog", "sentry-sdk",
    "prometheus-client", "waitress", "ujson", "orjson", "msgpack", "protobuf", "grpcio",
    "dramatiq", "rq", "apscheduler", "schedule", "arrow", "pendulum", "humanize", "freezegun",
    "faker", "factory-boy", "hypothesis", "mock", "responses", "requests-mock", "vcrpy",
    "moto", "pytest-asyncio", "anyio", "trio", "uvloop", "aiosqlite", "asyncpg", "alembic",
    "mako", "pydantic-settings", "python-multipart", "email-validator", "httptools", "watchfiles",
)))

POPULAR = {"npm": NPM_POPULAR, "pypi": PYPI_POPULAR}
