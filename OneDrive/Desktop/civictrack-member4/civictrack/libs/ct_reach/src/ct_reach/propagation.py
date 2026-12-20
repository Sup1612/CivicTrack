"""OWNER: M3. Hata-class rural path loss + DEM viewshed. Distances in meters, frequencies in MHz, heights in meters."""


def path_loss_db(d_m: float, f_mhz: float, h_tx_m: float, h_rx_m: float = 1.5, environment: str = "rural") -> float:
    raise NotImplementedError("M3")
