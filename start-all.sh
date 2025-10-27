#!/bin/bash

# Start all services for the German Tender System

echo "🚀 Starting German Tender System..."
echo ""

# Start Docker (database + adminer)
echo "📊 Starting PostgreSQL + Adminer..."
docker-compose up -d
sleep 3

# Start Backend API
echo "🔧 Starting Flask API..."
cd backend
python api.py &
API_PID=$!
cd ..
sleep 2

# Start Frontend
echo "🎨 Starting Next.js Frontend..."
cd frontend
npm run dev &
FRONTEND_PID=$!
cd ..

echo ""
echo "✅ All services started!"
echo ""
echo "🌐 Frontend:  http://localhost:3000"
echo "🔌 API:       http://localhost:5001"
echo "📊 Adminer:   http://localhost:8080"
echo "💾 PostgreSQL: localhost:5432"
echo ""
echo "Press Ctrl+C to stop all services"

# Wait for Ctrl+C
trap "echo ''; echo '🛑 Stopping services...'; kill $API_PID $FRONTEND_PID; docker-compose down; exit" INT
wait

