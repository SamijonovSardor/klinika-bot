#!/usr/bin/env bash
# Serverda yangi versiyani ishga tushiradi. GitHub Actions shu skriptni SSH orqali chaqiradi;
# deploy kaliti authorized_keys'da faqat shu skriptga cheklangan (command=...).
set -euo pipefail
cd "$(dirname "$0")"

git fetch --quiet origin main
git reset --quiet --hard origin/main   # serverda qo'lda o'zgartirilgan kod qolmasin (.env git'da yo'q — tegilmaydi)

docker compose build --quiet bot
docker compose up -d --remove-orphans
docker image prune -f >/dev/null

# Bot qayta ishga tushganini tekshirish
for i in $(seq 1 20); do
  if docker compose exec -T bot python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/healthz')" 2>/dev/null; then
    echo "deploy OK: $(git log --oneline -1)"
    exit 0
  fi
  sleep 3
done
echo "deploy XATO: bot javob bermayapti" >&2
docker compose logs --tail 30 bot >&2
exit 1
