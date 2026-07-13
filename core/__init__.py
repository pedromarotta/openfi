"""Connector-agnostic core for the open-finance-arg finance tracker.

Holds the shared machinery every connector reuses: normalized models, the
backend-agnostic Session/Response, the read-only write-guard, the
build_request/parse_response Operation pattern, base settings, and the connector
registry. Connectors (galicia, mercadopago, belo, ibkr, balanz) depend on this;
core depends on no connector.
"""
