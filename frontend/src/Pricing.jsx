import { useEffect, useState } from "react";
import { getPricing, joinWaitlist, startCheckout } from "./api";

export default function Pricing() {
  const [tiers, setTiers] = useState(null);
  const [email, setEmail] = useState("");
  const [msg, setMsg] = useState(null);

  useEffect(() => {
    getPricing()
      .then((d) => setTiers(d.tiers))
      .catch(() => setTiers(null));
  }, []);

  const choose = async (key) => {
    setMsg(null);
    try {
      const r = await startCheckout(key);
      if (r.mode === "live" && r.checkout_url) window.location.href = r.checkout_url;
      else setMsg(r.message || "Checkout unavailable.");
    } catch (e) {
      setMsg(e.message);
    }
  };

  const join = async (e) => {
    e.preventDefault();
    try {
      await joinWaitlist(email);
      setMsg("You're on the list.");
      setEmail("");
    } catch (err) {
      setMsg(err.message);
    }
  };

  if (!tiers) return null;

  return (
    <section style={{ marginTop: 40 }}>
      <h2>Pricing</h2>
      <div style={{ display: "flex", gap: 12, flexWrap: "wrap" }}>
        {Object.entries(tiers).map(([key, t]) => (
          <div key={key} style={{ border: "1px solid #ccc", padding: 16, minWidth: 180 }}>
            <h3>{t.name}</h3>
            {t.price_usd_month === null || t.price_usd_month === undefined ? (
              <p><b>Coming, waitlist</b></p>
            ) : (
              <p><b>{t.price_usd_month === 0 ? "Free" : `$${t.price_usd_month} / month`}</b></p>
            )}
            {t.quota_text && key === "free" && <p>{t.quota_text}</p>}
            {key !== "free" && t.price_usd_month > 0 && <button onClick={() => choose(key)}>Choose {t.name}</button>}
          </div>
        ))}
      </div>
      <form onSubmit={join} style={{ marginTop: 16 }}>
        <input
          type="email"
          required
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          placeholder="you@example.com"
          aria-label="Email for waitlist"
        />{" "}
        <button type="submit">Join waitlist</button>
      </form>
      {msg && <p>{msg}</p>}
    </section>
  );
}
