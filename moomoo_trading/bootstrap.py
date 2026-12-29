"""各層の部品を組み立てる。コマンドとMCPサーバーの両方が、同じ組み立てを使う。"""

from dataclasses import dataclass
from pathlib import Path

from .application.cancel import CancelService
from .application.holdings import Holdings, collect_holdings
from .application.orders import OrderService
from .infrastructure import opend
from .infrastructure.config import load_config
from .infrastructure.csv_files import CsvOrderSource, CsvSendLog


@dataclass(frozen=True)
class App:
    """設定は呼ばれるたびに読む。動き続けるMCPサーバーにも、上限額の変更をすぐ反映するため。"""

    base_dir: Path
    open_broker: object = opend.open_broker

    def is_stopped(self) -> bool:
        return (self.base_dir / "STOP").exists()

    def holdings(self) -> list[Holdings]:
        with self.open_broker(self._config(), "NONE") as broker:
            return collect_holdings(broker)

    def orders(self) -> OrderService:
        config = self._config()
        return OrderService(
            limits=config.limits,
            order_source=CsvOrderSource(self.base_dir / "orders.csv"),
            send_log=self._send_log(),
            is_stopped=self.is_stopped,
            open_broker=lambda: self.open_broker(config, "US"),
        )

    def cancels(self) -> CancelService:
        config = self._config()
        return CancelService(self._send_log(), open_broker=lambda: self.open_broker(config, "US"))

    def _config(self):
        return load_config(self.base_dir / "config.toml")

    def _send_log(self):
        return CsvSendLog(self.base_dir / "sent_orders.csv")
