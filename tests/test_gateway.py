from types import SimpleNamespace

from fastapi.testclient import TestClient

from cloud.gateway import gateway_api


class Store:
    def __init__(self):
        self.data = {}
        for op in ["get", "put", "items", "pop", "spawn"]:
            setattr(self, op, SimpleNamespace(aio=getattr(self, "_" + op)))

    async def _get(self, k):
        return self.data.get(k)

    async def _put(self, k, v):
        self.data[k] = v

    async def _pop(self, k, d):
        return self.data.pop(k, d)

    async def _items(self):
        for item in self.data.items():
            yield item

    async def _spawn(self, job, token):
        self.data["job/" + job].update(
            state="ready", token=token, url="https://worker.example"
        )
        return SimpleNamespace(object_id=job)


def test_sessions(monkeypatch):
    monkeypatch.setenv("CLASSROOM_PASSWORD", "test")
    mem = Store()
    app = gateway_api(mem, mem, 2)

    def client():
        return TestClient(app, base_url="https://testserver")

    alice, bob, carol = client(), client(), client()
    login = {"password": "test"}
    assert alice.post("/start", json={}).status_code == 401
    assert not mem.data
    for c in (alice, bob):
        assert c.post("/start", json=login).json()["state"] == "starting"
        token = c.get("/session").json()["token"]
        assert token == c.post("/start", json={}).json()["token"]
    assert alice.get("/session").json()["token"] != bob.get("/session").json()["token"]
    assert carol.post("/start", json=login).status_code == 503
    assert alice.post("/stop", json={}).json()["state"] == "asleep"
    assert alice.post("/stop", json={}).status_code == 200
    assert bob.get("/session").json()["state"] == "ready"
    assert sum(k.startswith("call/") for k in mem.data) == 1
    assert alice.get("/session").json()["state"] == "asleep"
    assert alice.post("/start", json={}).status_code == 200
    for i in range(20):
        carol.post("/start", json={})
    assert carol.post("/start", json={}).status_code == 429


def test_remembered_login_expires_on_password_rotation(monkeypatch):
    mem = Store()
    monkeypatch.setenv("CLASSROOM_PASSWORD", "first")
    base = "https://testserver"
    before = TestClient(gateway_api(mem, mem, 2), base_url=base)
    assert before.post("/start", json={"password": "first"}).is_success
    assert before.post("/stop", json={}).is_success
    assert before.get("/session").json()["state"] == "asleep"
    monkeypatch.setenv("CLASSROOM_PASSWORD", "second")
    after = TestClient(gateway_api(mem, mem, 2), base_url=base, cookies=before.cookies)
    assert after.get("/session").json()["state"] == "login"
    assert after.post("/start", json={"password": "first"}).status_code == 401
    assert after.post("/start", json={"password": "second"}).is_success


def test_gateway_assets(monkeypatch):
    monkeypatch.setenv("CLASSROOM_PASSWORD", "private-test-secret")
    mem = Store()
    with TestClient(gateway_api(mem, mem, 2)) as client:
        for path, mime in {
            "/": "text/html",
            "/assets/lab.css": "text/css",
            "/assets/lab.js": "javascript",
            "/assets/fonts/unbounded-latin-wght-normal.woff2": "font/woff2",
            "/logo/logo_white_bg.jpg": "image/jpeg",
        }.items():
            response = client.get(path)
            assert response.is_success and mime in response.headers["content-type"]
            assert b"private-test-secret" not in response.content
        assert client.get("/.env.classroom").status_code == 404
        assert not mem.data
