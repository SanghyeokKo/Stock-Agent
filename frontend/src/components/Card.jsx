export function Card({ title, children, right, className = "" }) {
  return (
    <section className={`bg-ink-soft border border-ink-line rounded-xl ${className}`}>
      {(title || right) && (
        <header className="flex items-center justify-between px-5 py-3.5 border-b border-ink-line">
          <h2 className="text-[13px] font-medium text-muted tracking-wide uppercase">{title}</h2>
          {right}
        </header>
      )}
      <div className="p-5">{children}</div>
    </section>
  );
}
