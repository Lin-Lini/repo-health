#!/usr/bin/env bash
# Create a local development configuration without a checked-in database password.
set -euo pipefail

if [[ -e .env ]]; then
  echo '.env already exists; keeping it unchanged.' >&2
  exit 1
fi

python3 - <<'PY'
from pathlib import Path
import secrets

template = Path('.env.example').read_text(encoding='utf-8')
password = secrets.token_urlsafe(24)
template = template.replace('POSTGRES_PASSWORD=\n', f'POSTGRES_PASSWORD={password}\n', 1)
template = template.replace('DATABASE_URL=\n',
                            f'DATABASE_URL=postgresql+psycopg://repohealth:{password}@localhost:5432/repohealth\n', 1)
path = Path('.env')
path.write_text(template, encoding='utf-8')
path.chmod(0o600)
print('Created .env with a local database password.')
PY
