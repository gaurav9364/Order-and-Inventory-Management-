def test_frontend_and_assets(client):
    response = client.get("/")
    assert response.url.path == "/app/"
    assert response.status_code == 200
    assert "OrderFlow" in response.text and "login-form" in response.text
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert response.headers["cache-control"] == "no-store"
    js = client.get("/app/app.js")
    assert js.status_code == 200 and "fetch('/api/v1'" in js.text
    assert client.get("/app/styles.css").status_code == 200


def test_public_ui_requires_login_for_data(client):
    client.headers.pop("Authorization")
    assert client.get("/app/").status_code == 200
    assert client.get("/api/v1/dashboard").status_code == 401
    assert client.get("/api/v1/orders").status_code == 401
