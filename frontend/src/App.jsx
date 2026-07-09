import { useState } from "react";
import { DEFAULT_STYLE } from "./constants";

const API = import.meta.env.VITE_API_URL?.trim() || "";

function isTrackResponse(data) {
  return (
    data &&
    typeof data.track_id === "string" &&
    data.track_id.length > 0 &&
    data.status === "completed" &&
    typeof data.style === "string" &&
    data.style.length > 0 &&
    typeof data.audio_url === "string" &&
    data.audio_url.length > 0 &&
    typeof data.cost === "number" &&
    typeof data.monetized === "boolean"
  );
}

export default function App() {
  const [style, setStyle] = useState(DEFAULT_STYLE);
  const [loading, setLoading] = useState(false);
  const [track, setTrack] = useState(null);
  const [error, setError] = useState(null);

  const generate = async () => {
    if (!API) {
      setError("Missing VITE_API_URL");
      return;
    }

    setLoading(true);
    setError(null);
    setTrack(null);

    try {
      const res = await fetch(`${API}/api/generate-music`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ style })
      });

      const data = await res.json();

      if (!res.ok) {
        setError(data.detail || "Music generation failed");
        return;
      }

      if (!isTrackResponse(data)) {
        setError("Invalid response from API");
        return;
      }

      setTrack(data);
    } catch {
      setError("API connection failed");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div style={{ padding: 30, fontFamily: "Arial" }}>
      <h1>🎧 OmniCreate AI</h1>

      {/* USER INPUT LAYER */}
      <input
        value={style}
        onChange={(e) => setStyle(e.target.value)}
        placeholder="Enter style (drill, cinematic, trap...)"
        style={{ padding: 10, width: "100%", marginBottom: 10 }}
      />

      <button onClick={generate} disabled={loading}>
        {loading ? "Generating..." : "Generate Beat"}
      </button>

      {loading && <p>Generating audio from the backend...</p>}

      {/* ERROR STATE */}
      {error && <p style={{ color: "red" }}>{error}</p>}

      {/* OUTPUT STATE */}
      {track && (
        <div style={{ marginTop: 20 }}>
          <h3>Result</h3>

          <p><b>ID:</b> {track.track_id}</p>
          <p><b>Status:</b> {track.status}</p>
          <p><b>Style:</b> {track.style}</p>
          <p><b>Cost:</b> ${track.cost.toFixed(2)}</p>
          <p><b>Monetized:</b> {track.monetized ? "Yes" : "No"}</p>

          <audio controls style={{ width: "100%", marginTop: 10 }}>
            <source src={track.audio_url} />
          </audio>

          <pre style={{ marginTop: 10 }}>
            {JSON.stringify(track, null, 2)}
          </pre>
        </div>
      )}
    </div>
  );
}
