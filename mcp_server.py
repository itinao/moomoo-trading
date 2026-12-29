"""MCPサーバーの入口。AIのアプリが起動する。中身は moomoo_trading にある。"""

from pathlib import Path

from moomoo_trading.bootstrap import App
from moomoo_trading.mcp_server import create_server

if __name__ == "__main__":
    create_server(App(Path(__file__).resolve().parent)).run()
