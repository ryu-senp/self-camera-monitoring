# PTZ ONVIF Fix — Diagnóstico y corrección de ConnectionAborted

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Hacer funcionar el control PTZ de la cámara, cuyo puerto ONVIF responde con "ConnectionAborted / RemoteDisconnected" al usar el path default `/onvif/device_service`.

**Architecture:** Dos frentes paralelos: (1) un script de diagnóstico que determina qué protocolo habla el puerto 5000 sin depender de `onvif-zeep`; (2) actualizar `PTZController._init_service()` para probar múltiples paths ONVIF y fallback HTTPS antes de rendirse. El resultado del diagnóstico determina qué rama del fix aplicar.

**Tech Stack:** Python `socket`, `http.client`, `ssl`, `requests` (ya instalado como dep. de onvif-zeep), `python-onvif-zeep`, PyQt5.

---

## File Structure

| Archivo | Cambio |
|---|---|
| `scripts/probe_camera.py` | **Crear** — script standalone de diagnóstico (no toca la app) |
| `core/ptz_controller.py` | **Modificar** — `_init_service()` prueba múltiples paths y HTTPS |
| `ui/network_scan_dialog.py` | **Modificar** — `_PtzTestWorker` muestra error completo + prueba paths |

---

## Task 1: Script de diagnóstico de puerto

Antes de cambiar código, necesitamos saber exactamente qué hay en el puerto 5000. Este script lo determina sin depender de onvif-zeep.

**Files:**
- Create: `scripts/probe_camera.py`

- [ ] **Step 1: Crear el script**

```python
#!/usr/bin/env python3
"""
Diagnóstico de puerto para cámaras IP.
Uso: python scripts/probe_camera.py 192.168.X.X 5000
"""
import sys, socket, ssl, http.client

def probe_raw_tcp(host, port, timeout=3):
    """Envía HTTP GET crudo y muestra los primeros 500 bytes de respuesta."""
    print(f"\n=== TCP raw GET a {host}:{port} ===")
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect((host, port))
        s.sendall(b"GET / HTTP/1.0\r\nHost: " + host.encode() + b"\r\n\r\n")
        data = b""
        while True:
            chunk = s.recv(1024)
            if not chunk:
                break
            data += chunk
            if len(data) > 500:
                break
        s.close()
        print(f"Respuesta ({len(data)} bytes):")
        try:
            print(data[:500].decode("utf-8", errors="replace"))
        except Exception:
            print(f"[binario] {data[:100].hex()}")
    except Exception as e:
        print(f"Error: {e}")

def probe_https(host, port, timeout=3):
    """Intenta TLS handshake para ver si el puerto habla HTTPS."""
    print(f"\n=== TLS/HTTPS en {host}:{port} ===")
    try:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        with ctx.wrap_socket(socket.create_connection((host, port), timeout=timeout)) as s:
            print(f"TLS OK — cert subject: {s.getpeercert()}")
            s.sendall(b"GET / HTTP/1.0\r\nHost: " + host.encode() + b"\r\n\r\n")
            data = s.recv(500)
            print(f"Respuesta HTTPS: {data[:200].decode('utf-8', errors='replace')}")
    except ssl.SSLError as e:
        print(f"No es TLS: {e}")
    except Exception as e:
        print(f"Error: {e}")

def probe_onvif_paths(host, port, user="", pwd="", timeout=5):
    """Prueba los paths ONVIF más comunes via HTTP."""
    paths = [
        "/onvif/device_service",
        "/onvif/services",
        "/onvif/device",
        "/device_service",
        "/ONVIF/device_service",
        "/onvif",
    ]
    soap_body = """<?xml version="1.0" encoding="utf-8"?>
<soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope"
               xmlns:tds="http://www.onvif.org/ver10/device/wsdl">
  <soap:Body>
    <tds:GetSystemDateAndTime/>
  </soap:Body>
</soap:Envelope>"""
    print(f"\n=== Probando paths ONVIF en {host}:{port} ===")
    for path in paths:
        try:
            conn = http.client.HTTPConnection(host, port, timeout=timeout)
            conn.request(
                "POST", path,
                body=soap_body,
                headers={
                    "Content-Type": "application/soap+xml",
                    "Host": f"{host}:{port}",
                },
            )
            resp = conn.getresponse()
            body = resp.read(300).decode("utf-8", errors="replace")
            print(f"  {path} → HTTP {resp.status}: {body[:120]}")
            conn.close()
        except Exception as e:
            print(f"  {path} → Error: {e}")

if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Uso: python scripts/probe_camera.py <ip> <puerto> [usuario] [contraseña]")
        sys.exit(1)
    host = sys.argv[1]
    port = int(sys.argv[2])
    user = sys.argv[3] if len(sys.argv) > 3 else ""
    pwd  = sys.argv[4] if len(sys.argv) > 4 else ""
    probe_raw_tcp(host, port)
    probe_https(host, port)
    probe_onvif_paths(host, port, user, pwd)
```

- [ ] **Step 2: Ejecutar contra la cámara**

```bash
python scripts/probe_camera.py 192.168.X.X 5000 usuario contraseña
```

**Interpretar resultado:**

| Respuesta TCP raw | Significado | Acción |
|---|---|---|
| `HTTP/1.x 200` o `HTTP/1.x 400` | Es HTTP, path incorrecto | Implementar Task 2 |
| `HTTP/1.x 401` | Es ONVIF con auth | Verificar credenciales |
| Bytes binarios / sin respuesta HTTP | Protocolo propietario (SDK) | ONVIF NO está en este puerto |
| TLS handshake OK | Es HTTPS | Implementar Task 3 |
| `ConnectionAborted` en todos los paths | No habla HTTP en absoluto | Buscar ONVIF en otro puerto |

---

## Task 2: Multi-path ONVIF en PTZController

Si el diagnóstico muestra que el puerto 5000 responde HTTP pero con código distinto de 200/401, el path `/onvif/device_service` está mal. Actualizar `_init_service()` para probar todos los paths comunes.

**Files:**
- Modify: `core/ptz_controller.py`

- [ ] **Step 1: Reemplazar `_init_service()`**

Localizar el método actual (líneas 44–52) y reemplazarlo completo:

```python
_ONVIF_PATHS = [
    "/onvif/device_service",   # estándar
    "/onvif/services",
    "/onvif/device",
    "/device_service",
    "/ONVIF/device_service",   # algunas Dahua
]

def _init_service(self):
    host, port, user, pwd = self._resolve_credentials()
    last_exc: Exception | None = None

    for path in _ONVIF_PATHS:
        for scheme in ("http", "https"):
            try:
                print(f"[PTZ] '{self._config.name}' probando {scheme}://{host}:{port}{path} ...")
                # python-onvif-zeep acepta adjust_port=False para no redirigir
                cam = ONVIFCamera(host, port, user, pwd, _WSDL_DIR,
                                  encrypt=(scheme == "https"))
                # Forzar el path manualmente si no es el default
                if path != "/onvif/device_service":
                    devicemgmt_url = f"{scheme}://{host}:{port}{path}"
                    cam.devicemgmt = cam.create_devicemgmt_service()
                    cam.devicemgmt._client._binding_options["address"] = devicemgmt_url
                media       = cam.create_media_service()
                self._ptz   = cam.create_ptz_service()
                profiles    = media.GetProfiles()
                self._token = profiles[0].token
                print(f"[PTZ] '{self._config.name}' listo en {scheme}://{host}:{port}{path}")
                return
            except Exception as exc:
                err = str(exc).lower()
                if "401" in err or "unauthorized" in err:
                    # Credenciales incorrectas — no tiene sentido probar más paths
                    raise RuntimeError(
                        f"ONVIF en {host}:{port}{path} — credenciales incorrectas"
                    ) from exc
                print(f"[PTZ] {scheme}://{host}:{port}{path} falló: {exc}")
                last_exc = exc

    raise RuntimeError(
        f"No se encontró servicio ONVIF en {host}:{port} "
        f"(probados {len(_ONVIF_PATHS)} paths en HTTP y HTTPS)"
    ) from last_exc
```

- [ ] **Step 2: Agregar `_ONVIF_PATHS` como constante de módulo**

En `core/ptz_controller.py`, después de la línea `_WSDL_DIR = ...`, agregar:

```python
_ONVIF_PATHS = [
    "/onvif/device_service",
    "/onvif/services",
    "/onvif/device",
    "/device_service",
    "/ONVIF/device_service",
]
```

Y en `_init_service()` referenciar `_ONVIF_PATHS` directamente (sin el `=` local).

- [ ] **Step 3: Verificar manualmente**

```bash
python main.py
```

Seleccionar cámara → panel PTZ → ▲ → consola debe mostrar cada intento hasta que uno funcione.

---

## Task 3: Mostrar error completo en el diálogo "Probar PTZ"

Actualmente `_PtzTestWorker` trunca la excepción. Necesitamos el mensaje completo para diagnosticar.

**Files:**
- Modify: `ui/network_scan_dialog.py` — clase `_PtzTestWorker` (líneas ~366–388)

- [ ] **Step 1: Actualizar `_PtzTestWorker.run()`**

```python
def run(self):
    import os, time
    from onvif import ONVIFCamera

    wsdl_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "wsdl")
    host = self._ip
    port = self._port

    _PATHS = [
        "/onvif/device_service",
        "/onvif/services",
        "/onvif/device",
        "/device_service",
        "/ONVIF/device_service",
    ]
    last_err = ""
    for path in _PATHS:
        for scheme in ("http", "https"):
            try:
                cam   = ONVIFCamera(host, port, self._user, self._pwd, wsdl_dir,
                                    encrypt=(scheme == "https"))
                if path != "/onvif/device_service":
                    url = f"{scheme}://{host}:{port}{path}"
                    cam.devicemgmt = cam.create_devicemgmt_service()
                    cam.devicemgmt._client._binding_options["address"] = url
                media = cam.create_media_service()
                ptz   = cam.create_ptz_service()
                token = media.GetProfiles()[0].token
                req   = ptz.create_type("ContinuousMove")
                req.ProfileToken = token
                req.Velocity = {"PanTilt": {"x": 0.0, "y": 0.3}, "Zoom": {"x": 0.0}}
                ptz.ContinuousMove(req)
                time.sleep(0.5)
                ptz.Stop({"ProfileToken": token})
                self.result.emit(True, f"✓ PTZ OK — {scheme}://{host}:{port}{path}")
                return
            except Exception as exc:
                err = str(exc).lower()
                if "401" in err or "unauthorized" in err or "not authorized" in err:
                    self.result.emit(False, "Credenciales incorrectas (401)")
                    return
                last_err = str(exc)

    self.result.emit(False, f"Sin respuesta ONVIF en {host}:{port} — {last_err[:120]}")
```

- [ ] **Step 2: Probar en el diálogo**

1. `python main.py` → escanear red → "Agregar cámara"
2. Ingresar usuario y contraseña
3. Seleccionar puerto 5000 en el combo
4. Clic "🕹 Probar PTZ"
5. El label debe mostrar exactamente qué path funcionó o el error completo

---

## Task 4: Campo ONVIF URL manual como fallback

Si ningún path automático funciona (protocolo propietario en 5000, cámara sin ONVIF), dar al usuario la opción de ingresar la URL ONVIF completa a mano.

**Files:**
- Modify: `ui/network_scan_dialog.py` — `_AddCameraDialog._setup_ui()` y `_PtzTestWorker`
- Modify: `core/camera.py` — agregar campo `onvif_path` a `CameraConfig`
- Modify: `core/ptz_controller.py` — `_init_service()` respeta `onvif_path` si está configurado

- [ ] **Step 1: Agregar `onvif_path` a `CameraConfig`**

En `core/camera.py`, dentro del dataclass `CameraConfig`:

```python
onvif_path: str = "/onvif/device_service"   # path ONVIF, vacío = auto-detect
```

- [ ] **Step 2: Agregar campo en el diálogo**

En `_AddCameraDialog._setup_ui()`, después del row de ONVIF puerto:

```python
self._onvif_path = QLineEdit("/onvif/device_service")
self._onvif_path.setPlaceholderText("/onvif/device_service")
# ...
form.addRow(lbl("ONVIF path:"), self._onvif_path)
```

Agregar getter:
```python
def get_onvif_path(self) -> str:
    return self._onvif_path.text().strip() or "/onvif/device_service"
```

- [ ] **Step 3: Guardar `onvif_path` al agregar cámara**

En `NetworkScanDialog._on_add_requested()`, al construir `CameraConfig`:

```python
onvif_path = dialog.get_onvif_path(),
```

- [ ] **Step 4: Usar `onvif_path` en `PTZController._init_service()`**

Al inicio de `_init_service()`, si `self._config.onvif_path` está configurado, usarlo como único path a probar en vez de iterar todos:

```python
configured_path = getattr(self._config, "onvif_path", "") or ""
paths_to_try = [configured_path] if configured_path else _ONVIF_PATHS
```

- [ ] **Step 5: Verificar manualmente**

1. Abrir diálogo → cambiar "ONVIF path" a `/ONVIF/device_service`
2. Clic "🕹 Probar PTZ" → debe intentar solo ese path
3. Si funciona, agregar cámara y verificar que PTZ funciona desde el panel principal

---

## Orden de ejecución recomendado

1. **Task 1 primero** — el diagnóstico determina qué tasks implementar:
   - Si TCP raw devuelve HTTP → implementar Tasks 2 y 3
   - Si devuelve TLS → implementar Task 3 (scheme https) solamente
   - Si devuelve binario → el puerto 5000 NO es ONVIF; revisar si hay otro puerto no detectado (probar `python scripts/probe_camera.py IP 80`) 
   - Si ningún path responde → implementar Task 4 para entrada manual

2. **Tasks 2 y 3** son complementarios y pueden implementarse juntos.

3. **Task 4** es el fallback de último recurso si la cámara usa un path completamente no estándar.
