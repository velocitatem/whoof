export default function Pricing() {
  const plans = [
    {
      name: "Open Source",
      price: "Free",
      features: ["All boilerplate code", "Docker configurations", "Basic ML setup", "Community support"],
    },
    {
      name: "Pro",
      price: "$49/month",
      features: ["Everything in Open Source", "Advanced configurations", "Priority support", "Custom integrations"],
    },
  ];

  return (
    <section className="border-t border-[var(--panel-edge)] px-4 py-20">
      <div className="mx-auto max-w-5xl">
        <h2 className="text-center font-[family-name:var(--font-display)] text-2xl font-semibold uppercase tracking-[0.2em] text-[var(--text-primary)] md:text-3xl">
          Pricing
        </h2>
        <div className="mt-14 grid gap-8 md:grid-cols-2">
          {plans.map((plan, index) => (
            <div
              key={index}
              className={`cyber-panel relative flex flex-col p-8 ${index === 1 ? "cyber-panel--accent ring-1 ring-[rgba(13,148,136,0.25)]" : ""}`}
            >
              <p className="font-mono text-[10px] uppercase tracking-[0.35em] text-[var(--accent)]">{plan.name}</p>
              <p className="mt-4 font-[family-name:var(--font-display)] text-4xl font-bold text-[var(--text-primary)]">{plan.price}</p>
              <ul className="mt-8 flex-1 space-y-3 text-sm text-[var(--text-muted)]">
                {plan.features.map((feature, featureIndex) => (
                  <li key={featureIndex} className="flex gap-3 font-mono text-xs">
                    <span className="text-[var(--accent)]">+</span>
                    {feature}
                  </li>
                ))}
              </ul>
              <button type="button" className="cyber-btn-primary mt-10 w-full py-3">
                Choose Plan
              </button>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
