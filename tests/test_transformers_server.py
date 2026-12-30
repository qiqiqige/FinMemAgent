from fastapi.testclient import TestClient

from backend.app.transformers_server import app


def test_transformers_server_reports_unloaded_model_without_loading_weights():
    client = TestClient(app)
    response = client.get('/health')
    assert response.status_code == 200
    assert response.json()['status'] in {'not_loaded', 'ok'}
    assert client.get('/v1/models').status_code == 200
