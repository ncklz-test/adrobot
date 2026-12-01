"""`adrobot` console script: run the backend with uvicorn on HOST:PORT."""

import uvicorn

from adrobot.api import create_app
from adrobot.config import Settings


def main() -> None:
    settings = Settings()
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()
