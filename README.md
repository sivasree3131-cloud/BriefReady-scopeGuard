# BriefReady · scopeGuard

Needs Python 3.10+ and Node 18+. No database to install (data is saved in backend/data).

## Terminal 1 - backend
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn server:app --reload --port 8010

## Terminal 2 - frontend
cd frontend
npm install
npm run dev

Open http://localhost:5173
Check the backend: http://localhost:8010/api/health  (must show "engine":"r7-2026-12-13")

Real MongoDB instead of files: in backend/.env set DB_MODE=mongo and MONGO_URL=mongodb://localhost:27017
