"use client";

import { useEffect, useState } from "react";

export default function ClientClock() {
  const [now, setNow] = useState<string | null>(null);

  useEffect(() => {
    const tick = () =>
      setNow(
        new Intl.DateTimeFormat("en-GB", {
          dateStyle: "short",
          timeStyle: "medium",
          hour12: false,
        }).format(new Date())
      );
    tick();
    const id = setInterval(tick, 1000);
    return () => clearInterval(id);
  }, []);

  return (
    <span className="font-mono text-[11px] tabular-nums tracking-wide text-slate-500">
      {now ?? "—"}
    </span>
  );
}
