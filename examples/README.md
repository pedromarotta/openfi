# Examples — building an app on openfi

Start the service, then point either example at it.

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

## HTML dashboard (`dashboard.html`)

A single, zero-dependency file. Open it in a browser, enter the server URL + key,
and hit **Load**. Because it runs in the browser, the server must allow its origin:

```bash
# allow a dashboard served from localhost:5500 (e.g. VS Code Live Server)
export OPENFI_CORS_ORIGINS="http://localhost:5500"
openfi serve
```

Then serve the file from that origin (any static server), or just open it directly
and use a browser CORS-dev extension while experimenting.

## Anything else

The API is plain HTTP+JSON with an OpenAPI schema at `/openapi.json`, so you can
generate a typed client for any language, or explore it live at `/docs`.
