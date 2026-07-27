export default function Sparkline({ series, up, width = 120, height = 36 }) {
  if (!series?.length) return <div style={{ width, height }} />;
  const values = series.map((s) => s.value);
  const min = Math.min(...values), max = Math.max(...values);
  const span = max - min || 1;
  const pts = values.map((v, i) => {
    const x = (i / (values.length - 1)) * width;
    const y = height - ((v - min) / span) * (height - 4) - 2;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });
  const color = up ? "#e0483d" : "#3d7de0";
  return (
    <svg width={width} height={height} className="block">
      <polyline points={pts.join(" ")} fill="none" stroke={color}
                strokeWidth="1.5" strokeLinejoin="round" />
      {/* 마지막 점 강조 */}
      <circle cx={pts.at(-1).split(",")[0]} cy={pts.at(-1).split(",")[1]}
              r="2.5" fill={color} />
    </svg>
  );
}
