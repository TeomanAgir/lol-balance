def test_missing_key(client):
    # GÖREV 39: kimlik artık oturumdur (X-API-Key yalnız collector uçlarında);
    # "kimlik bilgisi yok" = oturum başlığı yok.
    client.headers.pop("Authorization")
    r = client.get("/api/v1/players")
    assert r.status_code == 401
    assert "detail" in r.json()


def test_wrong_key(client):
    r = client.get("/api/v1/players", headers={"X-API-Key": "yanlis"})
    assert r.status_code == 401
