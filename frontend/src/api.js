const API = import.meta.env.VITE_API_URL || "";

export async function generateMusic(payload) {
  const res = await fetch(`${API}/api/generate-music`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload)
  });

  if (!res.ok) throw new Error(`API failed with status ${res.status}`);

  return await res.json();
}
