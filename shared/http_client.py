import json
import urllib.error
import urllib.parse
import urllib.request


class ApiClient:
    def __init__(self, base_url="http://127.0.0.1:8765", role="client", author="user1", timeout=5):
        self.base_url = base_url.rstrip("/")
        self.role = role
        self.author = author
        self.timeout = timeout

    def _request(self, method, path, data=None, params=None):
        url = self.base_url + path
        if params:
            clean = {k: v for k, v in params.items() if v is not None and v != ""}
            if clean:
                url += "?" + urllib.parse.urlencode(clean)
        body = None
        headers = {
            "X-Role": self.role,
            "X-Author": self.author,
        }
        if data is not None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8")
                return resp.status, json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8")
            try:
                payload = json.loads(raw)
            except Exception:
                payload = {"ok": False, "error": raw or str(exc)}
            return exc.code, payload
        except Exception as exc:
            return 0, {"ok": False, "error": f"Нет связи с сервисом: {exc}", "offline": True}

    def get(self, path, params=None):
        return self._request("GET", path, params=params)

    def post(self, path, data=None):
        return self._request("POST", path, data=data)

    def put(self, path, data=None):
        return self._request("PUT", path, data=data)
