#!/bin/bash
set -e

echo "=== PriceTracker Starting ==="

# Wait for database
echo "Waiting for database..."
while ! pg_isready -h tracker_postgres -U tracker_user -d tracker_db -q 2>/dev/null; do
    sleep 1
done
echo "Database is ready."

# Run migrations
echo "Running database migrations..."
cd /app
alembic upgrade head

# Install Playwright browsers if not present
if [ ! -d "/root/.cache/ms-playwright" ]; then
    echo "Installing Playwright browsers..."
    playwright install chromium
fi

echo "Starting PriceTracker on port 8000..."
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
