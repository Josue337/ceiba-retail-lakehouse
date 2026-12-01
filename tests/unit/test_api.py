import json

from backend.handler import lambda_handler


def test_health_endpoint():
    event = {
        "httpMethod": "GET",
        "path": "/health",
    }

    response = lambda_handler(event, None)
    body = json.loads(response["body"])

    assert response["statusCode"] == 200
    assert body["status"] == "ok"
    assert body["service"] == "ceiba-retail-api"
    assert body["version"] == "0.1.0"


def test_unknown_endpoint():
    event = {
        "httpMethod": "GET",
        "path": "/unknown",
    }

    response = lambda_handler(event, None)
    body = json.loads(response["body"])

    assert response["statusCode"] == 404
    assert body["error"] == "Not found"
