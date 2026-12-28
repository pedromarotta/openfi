# Examples — building an app on openfi

Start the service, then point the example at it.

```bash
export OPENFI_API_KEYS="demo-key"
openfi serve                       # http://127.0.0.1:8000
```

## Python client (`python_client.py`)

Standard-library only — no dependencies. Copy the `OpenfiClient` class into your app.

```bash
export OPENFI_URL=http://127.0.0.1:8000
export OPENFI_KEY=demo-key
python examples/python_client.py
```

## Dashboard

It's part of the server now: run `openfi serve`, then open http://127.0.0.1:8000/ and
enter the key. The page is one file with no dependencies,
[`openfi/api/dashboard.html`](../openfi/api/dashboard.html), if you want to copy it.

## Anything else

The API is plain HTTP+JSON with an OpenAPI schema at `/openapi.json`, so you can
generate a typed client for any language, or explore it live at `/docs`.
