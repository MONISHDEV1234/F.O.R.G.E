# F.O.R.G.E — Fault Observation & Real-time Gateway Engine

> **Next-Generation Predictive Maintenance & 3D Digital Twin Platform** powered by Real-time Telemetry, Machine Learning Anomaly Detection, and Google Gemini LLM Root-Cause Diagnostics.

---

## ⚡ Overview

**F.O.R.G.E (Fault Observation & Real-time Gateway Engine)** is an industrial-grade predictive maintenance platform. It synthesizes real-time high-frequency (10Hz) physics telemetry for industrial machinery, detects multi-variate operational anomalies in real time using Machine Learning (Isolation Forest), and automatically generates automated root-cause diagnostic analyses using Google Gemini AI.

The platform provides live 3D Digital Twin visualization and dedicated dashboard views for Operators, Reliability Engineers, and Administrators.

---

## 🔥 Key Features

- **🌀 High-Frequency Physics Simulator:** Simulates real-time industrial machinery telemetry (Spindle RPM, Thermal Drift, Vibration Spectrum, Current Draw) at 10Hz with dynamic fault injection modes (Thermal Runaway, Bearing Wear, Voltage Spikes).
- **🤖 Real-Time ML Anomaly Detection:** Utilizes an Isolation Forest machine learning model scanning a 22-dimensional feature space to compute instantaneous health and risk scores (0–100%).
- **🧠 Google Gemini LLM Diagnostics:** Automatically captures a 30-second telemetry snapshot upon anomaly detection and prompts Gemini LLM to synthesize a structured Root Cause Analysis (RCA) and actionable mitigation steps.
- **🧊 3D Digital Twin Visualizer:** Built using Three.js / React Three Fiber (`@react-three/fiber`), displaying interactive real-time 3D models of industrial equipment synced directly with live sensor values.
- **⚡ Zero-Lag High-Performance Frontend:** Employs a custom `useRef` + `requestAnimationFrame` loop bypassing React re-renders to stream 10Hz telemetry smoothly at 60 FPS.
- **👥 Dynamic Persona Dashboards:** Custom role-tailored user interfaces for Operators, Engineers, and Admins with real-time SSE event feeds, interactive metric controls, and system tweak panels.

---

## 🛠️ Architecture & Tech Stack

### **Frontend**
- **Framework:** React 19 + Vite
- **3D Graphics:** Three.js, `@react-three/fiber`, `@react-three/drei`
- **Styling:** TailwindCSS v4 (Glassmorphism & Dark Industrial Theme)
- **State Management:** Zustand
- **Streaming:** Server-Sent Events (SSE)

### **Backend**
- **Framework:** Python Flask
- **Database:** SQLite (WAL-mode for concurrent read/write throughput)
- **Machine Learning:** `scikit-learn` (Isolation Forest)
- **Generative AI:** Google Gemini API (`google-generativeai`)

---

## 📁 Repository Structure

```text
F.O.R.G.E/
├── backend/
│   ├── app.py                     # Flask backend entry point
│   ├── database/                  # SQLite schemas & WAL connection pool
│   ├── llm_service/               # Google Gemini client integration
│   ├── ml_engine/                 # Isolation Forest & Feature Engineering
│   ├── routes/                    # API Endpoints (Auth, Alerts, SSE, Control)
│   ├── services/                  # Diagnosis triggers & Business logic
│   └── simulator/                 # Physics engine & fault generators
├── frontend/
│   ├── src/
│   │   ├── canvas/                # React Three Fiber 3D Scene components
│   │   ├── components/            # Reusable UI (MachineCard, RiskGauge, AIAlertLog)
│   │   ├── hooks/                 # Custom high-performance hooks (useSSEStream)
│   │   ├── pages/                 # Role views (Engineer, Operator, Admin, Login)
│   │   ├── services/              # Axios API layer
│   │   └── state/                 # Zustand state stores
│   └── index.css                  # Global Tailwind & animations
├── architecture.md                # Detailed system architecture document
├── project_context.md             # Developer context & memory
├── run.bat                        # One-click startup script
└── setup.bat                      # Initial setup script
```

---

## 🚀 Quick Start & Installation

### Prerequisites
- **Node.js** (v18+)
- **Python** (v3.10+)
- **Google Gemini API Key**

### 1. Clone the Repository
```bash
git clone https://github.com/MONISHDEV1234/F.O.R.G.E.git
cd F.O.R.G.E
```

### 2. Quick Setup (Windows)
Run the provided setup script:
```cmd
setup.bat
```

### 3. Manual Configuration

#### Backend Setup
```bash
cd backend
python -m venv venv
# On Windows:
venv\Scripts\activate
# On Linux/macOS:
source venv/bin/activate

pip install -r requirements.txt
```
Create a `.env` file in the `backend/` directory:
```env
JWT_SECRET=your_jwt_secret_here
GEMINI_API_KEY=your_gemini_api_key_here
```

#### Frontend Setup
```bash
cd frontend
npm install
```

---

## 🏃 Running the Application

To start both the Backend (Flask) and Frontend (Vite) concurrently on Windows:
```cmd
run.bat
```

Or manually:
- **Backend:** `python backend/app.py` (runs on `http://localhost:5000`)
- **Frontend:** `cd frontend && npm run dev` (runs on `http://localhost:5173`)

---

## 📜 License

This project is licensed under the MIT License - see the LICENSE file for details.
