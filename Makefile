PYTHON ?= python3
COMPOSE ?= docker compose
export CHAT_UID := $(shell id -u)
export CHAT_GID := $(shell id -g)

.PHONY: help server web ui test cert build up down logs config
help:
	@echo "Local: make server | web | ui | test | cert"
	@echo "Docker: make build | up | down | logs | config"

server:
	$(PYTHON) insights.py
web:
	$(PYTHON) serve_client.py
ui:
	$(PYTHON) UI.py
test:
	$(PYTHON) -m unittest -v
cert:
	@mkdir -p variables/certs
	@cd variables/certs && umask 077 && \
		test ! -e server.key && test ! -e server.crt && \
		openssl req -x509 -newkey rsa:2048 -nodes -days 30 \
		-subj "/CN=localhost" -addext "subjectAltName=DNS:localhost,IP:127.0.0.1" \
		-keyout server.key -out server.crt
build:
	$(COMPOSE) build websocket
up: build
	$(COMPOSE) up -d --no-build
down:
	$(COMPOSE) down
logs:
	$(COMPOSE) logs -f
config:
	$(COMPOSE) config
