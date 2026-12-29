from __future__ import annotations
import os
import queue
import socket
from onvif import ONVIFCamera
from PyQt5.QtCore import QThread, pyqtSignal

from core.camera import CameraConfig

_ONVIF_CANDIDATE_PORTS = [80, 8080, 8000, 8888, 8899, 2000, 8090, 8181]


def _open_http_ports(host: str, candidates: list[int]) -> list[int]:
    """Retorna qué puertos de la lista están abiertos (TCP) en el host."""
    open_ports = []
    for p in candidates:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(0.5)
            if s.connect_ex((host, p)) == 0:
                open_ports.append(p)
            s.close()
        except Exception:
            pass
    return open_ports

# WSDL files bundled en nvr_app/wsdl/
_WSDL_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "wsdl")


class PTZController:
    def __init__(self, config: CameraConfig):
        self._config = config
        self._ptz    = None
        self._token  = None

    def _resolve_credentials(self) -> tuple:
        """Devuelve (host, port, user, password).
        Si onvif_host está vacío, usa rtsp_host como fallback.
        """
        host = self._config.onvif_host or self._config.rtsp_host
        return host, self._config.onvif_port, self._config.username, self._config.password

    def _init_service(self):
        host, port, user, pwd = self._resolve_credentials()
        print(f"[PTZ] '{self._config.name}' conectando ONVIF {host}:{port} ...")
        cam          = ONVIFCamera(host, port, user, pwd, _WSDL_DIR)
        media        = cam.create_media_service()
        self._ptz    = cam.create_ptz_service()
        profiles     = media.GetProfiles()
        self._token  = profiles[0].token
        print(f"[PTZ] '{self._config.name}' listo")

    def move(self, pan: float, tilt: float, zoom: float):
        if self._ptz is None:
            self._init_service()
        req = self._ptz.create_type("ContinuousMove")
        req.ProfileToken = self._token
        req.Velocity = {
            "PanTilt": {"x": pan, "y": tilt},
            "Zoom":    {"x": zoom},
        }
        self._ptz.ContinuousMove(req)

    def stop_move(self):
        if self._ptz is None:
            return
        self._ptz.Stop({"ProfileToken": self._token})


class PTZWorker(QThread):
    """Ejecuta comandos PTZ en un hilo separado para no bloquear la UI."""
    error  = pyqtSignal(str)
    status = pyqtSignal(str)   # mensajes de progreso (puerto, estado)

    def __init__(self, config: CameraConfig, parent=None):
        super().__init__(parent)
        self._config = config
        self._queue: queue.Queue = queue.Queue()

    def send(self, pan: float, tilt: float, zoom: float):
        """Encola un comando move o stop (0, 0, 0)."""
        self._queue.put((pan, tilt, zoom))

    def shutdown(self):
        self._queue.put(None)   # poison pill
        self.wait(3_000)

    def run(self):
        port = self._config.onvif_port
        ctrl = PTZController(self._config)
        # Inicializar servicio en el primer comando real
        initialized = False
        while True:
            cmd = self._queue.get()
            if cmd is None:
                break
            pan, tilt, zoom = cmd
            try:
                if not initialized:
                    ctrl._init_service()
                    initialized = True
                    self.status.emit(f"ONVIF puerto {port} ✓")
                if pan == 0.0 and tilt == 0.0 and zoom == 0.0:
                    ctrl.stop_move()
                else:
                    ctrl.move(pan, tilt, zoom)
            except Exception as exc:
                initialized = False   # reintentar en el siguiente comando
                self.status.emit(f"Error puerto {port}")
                self.error.emit(f"PTZ '{self._config.name}': {exc}")
