interface KpiCardProps {
  title: string;
  value: string;
  color: string;
  background: string;
  border: string;
}

export default function KpiCard({
  title,
  value,
  color,
  background,
  border,
}: KpiCardProps) {
  return (
    <article
      className="rounded-xl border p-6"
      style={{
        backgroundColor: background,
        borderColor: border,
      }}
    >
      <h3 className="text-sm font-medium">
        {title}
      </h3>

      <p
        className="mt-3 text-2xl font-bold"
        style={{ color }}
      >
        {value}
      </p>
    </article>
  );
}
