import { useState } from "react";
import { generateMusic } from "./api";
import { DEFAULT_STYLE } from "./constants";

function isTrackResponse(data) {
  return (
    data &&
    data.status === "completed" &&
    typeof data.track_id === "string" &&
    typeof data.style === "string" &&
    typeof data.audio_url === "string" &&
    typeof data.cost === "number" &&
    typeof data.monetized === "boolean"
  );
}

export default function Dashboard() {
  const [result, setResult] = useState(null);
  const [style, setStyle] = useState(DEFAULT_STYLE);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  const generate = async () => {
    setLoading(true);
    setResult(null);
    setError(null);

    try {
      const data = await generateMusic(style);

      if (!isTrackResponse(data)) {
        throw new Error("Invalid response from API");
      }

      setResult(data);
    } catch (e) {
      setError(e.message || "API failed");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div>
      <input
        value={style}
        onChange={(e) => setStyle(e.target.value)}
        placeholder="Enter style"
        style={{ padding: 10, width: "100%", marginBottom: 10 }}
      />

      <button onClick={generate}>
        {loading ? "Generating..." : "Generate Beat"}
      </button>

      {loading && <p>Generating audio from the backend...</p>}
      {error && <p style={{ color: "red" }}>{error}</p>}

      {result && (
        <div style={{ marginTop: 20 }}>
          <p><b>ID:</b> {result.track_id}</p>
          <p><b>Status:</b> {result.status}</p>
          <p><b>Style:</b> {result.style}</p>
          <p><b>Cost:</b> ${result.cost.toFixed(2)}</p>
          <p><b>Monetized:</b> {result.monetized ? "Yes" : "No"}</p>
          <pre>{JSON.stringify(result, null, 2)}</pre>
        </div>
      )}
    </div>
  );
}
