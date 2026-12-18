---
description: Serve a project's HTTP API in production with uvicorn (ASGI) or gunicorn (WSGI), behind a reverse proxy, with the settings that production needs.
---

# Deploying the HTTP API

`combupy runserver` is for development: it reloads when the code changes, and serves from one
process. In production, serve the project's web application with uvicorn, an ASGI server, or
gunicorn, a WSGI server, behind a reverse proxy, such as nginx, that faces the network. Both give
the same answers. This guide deploys the tutorial's project, `grid`, on a Linux machine. Its steps
need servers of your own, so combupy's continuous integration doesn't run them, as it runs the
other guides.

```{warning}
The HTTP API of combupy 0.3 has no authentication: whoever reaches it reads everything that the
registry and the time series hold. Serve it only on a private network, or behind a proxy that
authenticates its callers, as the proxy below does.
```

## Before you start

On the machine that serves the project, you need:

- the project, in a folder such as `/srv/grid`, with its dependencies installed in a virtual
  environment, `combupy[api]` among them. A project that combupy 0.1 or 0.2 made needs the server
  files first: see {doc}`add-the-server-files`.
- its database migrated and its data applied, as in the {doc}`tutorial </tutorial/index>`;
- the database's URL in `COMBUPY_DATABASE_URL`, in the server's environment.

The servers find the project's settings from the folder they run in, as every `combupy` command
does: run them from the project's root.

## Settings for production

Check these settings before you serve the project. Environment variables override the settings
module, so a deployment can change them without changing the project: `COMBUPY_DEBUG=false`, for
example.

- `DEBUG` stays off, as it is by default. With it on, the answer to an unexpected error shows the
  exception and its traceback, which tell any caller about the server's code. With it off, the
  answer says only that an internal error happened, with the status 500, and the traceback goes
  to the `combupy.web` logger, which writes to the standard error unless you configure logging.
- `CORS_ALLOWED_ORIGINS` lists the origins of the web pages that may call the API from a browser,
  such as a dashboard's `https://dashboard.example.com`. It is empty by default, so that no other
  origin's page may. It never takes `*`: name each origin, in its environment variable separated
  by commas.
- Each server process has a pool of connections to the database, of `DATABASE_POOL_SIZE`
  connections, 5 by default, and `DATABASE_POOL_MAX_OVERFLOW` more while they are all in use, 10
  by default. A server of 4 processes may then open 60 connections: keep the total under the
  database's `max_connections`. A request that waits `DATABASE_POOL_TIMEOUT` seconds, 30 by
  default, for a connection is answered with the status 503, to try again later.
- `API_MAX_POINTS`, the point cap, is the most rows that an answer of points may hold, a million
  by default, and `API_PAGE_LIMIT` and `API_MAX_PAGE_LIMIT` the size of the pages of lists. Size
  them for your server and your callers.

## Serving with uvicorn

uvicorn comes with `combupy[api]`. Run it from the project's root, on the machine's loopback
address, where only the proxy reaches it:

```console
$ cd /srv/grid
$ .venv/bin/uvicorn grid.asgi:application --host 127.0.0.1 --port 8000 --workers 4
```

- `grid.asgi:application` is the application in the project's `grid/asgi.py`.
- `--workers` runs that many processes, each with its own application and its own pool of
  connections.
- uvicorn reads the scheme and the client's address from the proxy's `X-Forwarded-Proto` and
  `X-Forwarded-For` headers when the proxy is on the same machine. When it runs elsewhere, give
  its address with `--forwarded-allow-ips`. The links that the API answers, such as the `next`
  page of a list, then use the public scheme and host name.

## Serving with gunicorn

gunicorn isn't part of `combupy[api]`: install it in the project's environment with `pip install
gunicorn`. It serves the WSGI application, which runs the same application through a2wsgi:

```console
$ .venv/bin/gunicorn grid.wsgi:application --chdir /srv/grid --workers 4 --threads 8 --bind 127.0.0.1:8000
```

- `--chdir` runs it from the project's root.
- Each process answers as many requests at once as it has threads. A list answers quickly, but
  an answer of points holds its thread until the caller has received it all, since it is streamed.
- gunicorn trusts the `X-Forwarded-*` headers of a proxy on the same machine; give
  `--forwarded-allow-ips` the proxy's address when it runs elsewhere.

gunicorn may also run the ASGI application, with uvicorn's workers from the `uvicorn-worker`
package: `gunicorn grid.asgi:application -k uvicorn_worker.UvicornWorker`.

## Behind a reverse proxy

The proxy faces the network: it terminates TLS, authenticates the callers, and passes their
requests on to the server. With nginx:

```nginx
server {
    listen 443 ssl;
    server_name registry.example.com;
    ssl_certificate /etc/ssl/certs/registry.example.com.pem;
    ssl_certificate_key /etc/ssl/private/registry.example.com.key;

    location / {
        # The API has no authentication of its own.
        auth_basic "grid";
        auth_basic_user_file /etc/nginx/grid.htpasswd;

        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        # Pass points on as the server streams them, rather than once they have all arrived.
        proxy_buffering off;
        # Room for a large header: Combupy-Columns, in an answer of a wide pivot in CSV.
        proxy_buffer_size 64k;
        proxy_buffers 8 64k;
    }
}
```

- Give the API a host name of its own, as here, and pass the paths on unchanged: the links it
  answers, and its OpenAPI document at `/openapi.json`, name the paths it serves.
- Basic authentication is the simplest. An `auth_request` to a single sign-on service, or a
  proxy that checks a token, such as oauth2-proxy, serves the same purpose.
- With `proxy_buffering off`, a large answer of points reaches the caller as the database reads
  it.
- `proxy_buffer_size` is the room for the server's headers, 4 or 8 KB by default. An answer of
  points in CSV holds its `columns` map in the `Combupy-Columns` header, which a pivot of many
  columns makes tens of kilobytes long: with too little room, nginx answers 502 instead.
  `proxy_buffers` grows with it, as nginx needs its buffers at least as large. The caller's HTTP
  client may need room too: ask for Arrow or Parquet, which carry the map in their metadata, for a
  pivot of thousands of columns.

## Running as a service

With systemd, a unit starts the server with the machine, and again if it stops:

```ini
[Unit]
Description=The HTTP API of the grid registry
After=network.target

[Service]
User=grid
WorkingDirectory=/srv/grid
# COMBUPY_DATABASE_URL, and any other setting the deployment changes, one per line.
EnvironmentFile=/etc/grid/environment
ExecStart=/srv/grid/.venv/bin/uvicorn grid.asgi:application --host 127.0.0.1 --port 8000 --workers 4
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

The environment file keeps the database's password out of the unit: let only root read it.
systemd stops the server with `SIGTERM`, which uvicorn and gunicorn take as a request to shut
down gracefully.

## Checking the deployment

From another machine, ask for the OpenAPI document through the proxy, with the credentials it
asks for:

```console
$ curl -s -u ana https://registry.example.com/openapi.json
```

A JSON document that starts `{"openapi":"3.1.0"` means that the proxy, the server and the
project's settings work together. Without credentials, the proxy answers 401.
