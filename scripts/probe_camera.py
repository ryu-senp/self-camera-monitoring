#!/usr/bin/env python3
"""
Diagnóstico de puerto para cámaras IP.
Uso: python scripts/probe_camera.py 192.168.X.X 5000
     python scripts/probe_camera.py 192.168.X.X 5000 usuario contraseña
"""
import sys, socket, ssl, http.client

def probe_raw_tcp(host, port, timeout=3):
    """Envía HTTP GET crudo y muestra los primeros 500 bytes de respuesta."""
    print(f"\n=== TCP raw GET a {host}:{port} ===")
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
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
        print(f"Respuesta ({len(data)} bytes):")
        try:
            print(data[:500].decode("utf-8", errors="replace"))
        except Exception:
            print(f"[binario] {data[:100].hex()}")
    except Exception as e:
        print(f"Error: {e}")
    finally:
        s.close()

def probe_https(host, port, timeout=3):
    """Intenta TLS handshake para ver si el puerto habla HTTPS."""
    print(f"\n=== TLS/HTTPS en {host}:{port} ===")
    try:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        with ctx.wrap_socket(socket.create_connection((host, port), timeout=timeout)) as s:
            print(f"TLS OK — cipher: {s.cipher()}")
            s.sendall(b"GET / HTTP/1.0\r\nHost: " + host.encode() + b"\r\n\r\n")
            data = s.recv(500)
            print(f"Respuesta HTTPS: {data[:200].decode('utf-8', errors='replace')}")
    except ssl.SSLError as e:
        print(f"No es TLS: {e}")
    except Exception as e:
        print(f"Error: {e}")

def probe_onvif_paths(host, port, user="", pwd="", timeout=5):
    """Prueba los paths ONVIF más comunes via HTTP POST SOAP."""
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
            print(f"  {path} -> HTTP {resp.status}: {body[:120]}")
            conn.close()
        except Exception as e:
            print(f"  {path} -> Error: {e}")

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
