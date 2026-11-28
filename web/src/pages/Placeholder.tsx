export default function Placeholder({ title, phase }: { title: string; phase?: number }) {
  return (
    <section>
      <h1 className="text-2xl font-semibold">{title}</h1>
      {phase !== undefined && <p className="mt-2 text-slate-500">Coming in phase {phase}</p>}
    </section>
  );
}
