import { getLocale } from "@/libs/locales";

export default function Testimonials1() {
  const { common } = getLocale("en");

  return (
    <section className="border-t border-[var(--panel-edge)] px-4 py-20">
      <div className="mx-auto max-w-6xl">
        <h2 className="text-center font-[family-name:var(--font-display)] text-2xl font-semibold uppercase tracking-[0.2em] text-[var(--text-primary)] md:text-3xl">
          {common.testimonials.title}
        </h2>
        <div className="mt-14 grid gap-6 md:grid-cols-2">
          {common.testimonials.items.map((testimonial, index) => (
            <blockquote
              key={index}
              className="cyber-panel relative border-l-2 border-[var(--accent)] p-8 pl-10"
            >
              <p className="font-mono text-sm leading-relaxed text-[var(--text-muted)]">{`"${testimonial.content}"`}</p>
              <footer className="mt-6 flex items-center gap-3">
                <div className="h-px flex-1 bg-gradient-to-r from-[var(--accent)]/40 to-transparent" />
                <div className="text-right">
                  <p className="font-[family-name:var(--font-display)] text-sm font-semibold text-[var(--text-primary)]">
                    {testimonial.name}
                  </p>
                  <p className="font-mono text-[10px] uppercase tracking-wider text-[var(--text-muted)]">{testimonial.role}</p>
                </div>
              </footer>
            </blockquote>
          ))}
        </div>
      </div>
    </section>
  );
}
