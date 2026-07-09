from fastapi import WebSocket

try:
    from backend.main import app
except ImportError:
    from main import app

@app.websocket("/ws/music/create")
async def music_socket(websocket: WebSocket):
    await websocket.accept()
    await websocket.send_json(
        {
            "type": "deprecated",
            "message": "Use POST /api/generate-music for production generation requests.",
        }
    )
    await websocket.close()
