import { useState } from "react";
import { generateMusic } from "./api";
import Pricing from "./Pricing";

const STYLE_TABS = ["cinematic", "drill", "trap", "lofi"];

export default function App() {
  const [selectedTab, setSelectedTab] = useState(STYLE_TABS[0]);
  const [description, setDescription] = useState("");
  const [loading, setLoading] = useState(false);
  const [track, setTrack] = useState(null);
  const [error, setError] = useState(null);
  const [apiKey, setApiKey] = useState("");

  const generate = async () => {
    const composedStyle = description.trim()
      ? `${selectedTab} - ${description.trim()}`
      : selectedTab;

    setLoading(true);
    setError(null);
    setTrack(null);

    try {
      const data = await generateMusic({ style: composedStyle }, apiKey.trim());

      if (!data.track_id) {
        setError("Invalid response from engine");
        return;
      }

      setTrack(data);
    } catch (err) {
      setError(err.message || "API connection failed");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div style={{ padding: 30, fontFamily: "Arial" }}>
      <h1>🎧 OmniCreate AI</h1>

      <div style={{ display: "flex", gap: 8, marginBottom: 10, flexWrap: "wrap" }}>
        {STYLE_TABS.map((tab) => (
          <button
            key={tab}
            onClick={() => setSelectedTab(tab)}
            disabled={loading}
            aria-label={`Select ${tab} style`}
            style={{
              padding: "8px 12px",
              border: "1px solid #ccc",
              background: selectedTab === tab ? "#111" : "#fff",
              color: selectedTab === tab ? "#fff" : "#111"
            }}
          >
            {tab}
          </button>
        ))}
      </div>

      <textarea
        value={description}
        onChange={(e) => setDescription(e.target.value)}
        aria-label="Music description"
        placeholder="Describe the vibe, instruments, tempo, or mood..."
        style={{ padding: 10, width: "100%", marginBottom: 10, minHeight: 90 }}
      />

      <input
        type="password"
        value={apiKey}
        onChange={(e) => setApiKey(e.target.value)}
        aria-label="API key (optional)"
        placeholder="API key (optional, paid tiers)"
        style={{ display: "block", padding: 8, marginBottom: 10, width: "100%" }}
      />

      <button onClick={generate} disabled={loading}>
        {loading ? "Generating..." : "Generate Beat"}
      </button>

      {/* ERROR STATE */}
      {error && <p style={{ color: "red" }}>{error}</p>}

      {/* OUTPUT STATE */}
      {track && (
        <div style={{ marginTop: 20 }}>
          <h3>Result</h3>

          <p><b>ID:</b> {track.track_id}</p>
          <p><b>Style:</b> {track.style}</p>

          <audio controls style={{ width: "100%", marginTop: 10 }}>
            <source src={track.audio_url} />
          </audio>

          <pre style={{ marginTop: 10 }}>
            {JSON.stringify(track, null, 2)}
          </pre>
        </div>
      )}

      <Pricing />
    </div>
  );
}
