COMPOSE = docker compose -f docker-compose.prod.yml

.PHONY: deploy logs shell ps down backup restore health config

deploy:   ; ./deploy.sh $(TAG)
logs:     ; $(COMPOSE) logs -f --tail=200 $(SERVICE)
shell:    ; $(COMPOSE) exec api python manage.py shell
ps:       ; $(COMPOSE) ps
down:     ; $(COMPOSE) down
config:   ; $(COMPOSE) config -q && echo "compose file is valid"
# Nightly backups already run at 02:00 IST; this takes one now.
backup:   ; ./scripts/backup.sh
# make restore FILE=hrms-2026-12-01-0200.dump.enc TARGET=hrms_restore_check
restore:  ; ./scripts/restore.sh $(FILE) $(TARGET)
health:   ; $(COMPOSE) exec -T api curl -fsS http://127.0.0.1:8000/readyz
