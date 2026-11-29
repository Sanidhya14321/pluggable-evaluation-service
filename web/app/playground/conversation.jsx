"use client";

import { useRef, useState } from "react";

export default function Conversation() {
  const id = useRef(null);
  const [messages, setMessages] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function send(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const content = new FormData(form).get("prompt")?.trim();
    if (!content || busy) return;
    id.current ??= crypto.randomUUID();
    const pending = [...messages, { role: "user", content }];
    setError("");
    setBusy(true);
    try {
      const response = await fetch("/api/playground", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ conversation: id.current, messages: pending.slice(-25) }),
      });
      const data = await response.json();
      if (!response.ok) {
        setError(data.error);
        return;
      }
      setMessages([...pending, { role: "assistant", content: data.answer, trace: data.trace }]);
      form.reset();
    } catch {
      setError("Unable to reach the playground. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return <>
    <div aria-live="polite">
      {messages.map((message, index) => <article key={index}>
        <strong>{message.role === "user" ? "You" : "Assistant"}</strong>
        <p>{message.content}</p>
        {message.trace && <small>Trace {message.trace}</small>}
      </article>)}
    </div>
    <form onSubmit={send}>
      <label htmlFor="prompt">Message</label>
      <textarea id="prompt" name="prompt" required rows={3} maxLength={3000} disabled={busy} />
      <button type="submit" disabled={busy}>{busy ? "Waiting for assistant…" : "Send message"}</button>
    </form>
    {error && <p role="alert">{error}</p>}
  </>;
}
