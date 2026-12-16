-- Gateway-only mode has no tunnel route: raw TCP is unsupported, so
-- /tunnel/<service> must be 404. HTTP/S3/WS routes are covered by the main
-- gateway suite against the same image.
return {}
