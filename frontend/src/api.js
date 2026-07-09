const API = import.meta.env.VITE_API_URL?.trim() || "";

export async function generateMusic(style) {
  if (!API) throw new Error("Missing VITE_API_URL");

  const res = await fetch(`${API}/api/generate-music`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ style })
  });
  const data = await res.json();

  if (!res.ok) throw new Error(data.detail || "Music generation failed");

  return data;
}
